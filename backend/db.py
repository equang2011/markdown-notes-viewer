"""SQLite index over the note files.

The files in UPLOADS_DIR are the source of truth. Everything here can be rebuilt
from them, apart from `created_at` and the collection, pin and archive state of
HTML notes, which have nowhere else to live.

Every call opens its own connection: it's cheap, and no connection is ever
shared between threads.
"""

import html
import json
import logging
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from config import UPLOADS_DIR
from frontmatter import split_frontmatter
from notefields import ALLOWED_EXTENSIONS, is_markdown, note_fields

DB_FILE = UPLOADS_DIR / "notes.db"
LEGACY_NAME = "notes.json"
UNFILED = "__unfiled__"

# uvicorn only configures its own loggers; through any other name the startup
# summary below would be silently dropped.
log = logging.getLogger("uvicorn.error")

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    filename    TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    collection  TEXT,                       -- NULL = unfiled
    pinned      INTEGER NOT NULL DEFAULT 0,
    meta        TEXT NOT NULL DEFAULT '{}', -- JSON object
    size_bytes  INTEGER NOT NULL,
    created_at  TEXT NOT NULL,              -- ISO 8601 UTC
    updated_at  TEXT NOT NULL,
    archived    INTEGER NOT NULL DEFAULT 0  -- added in version 2
);

CREATE TABLE IF NOT EXISTS note_tags (
    filename TEXT NOT NULL REFERENCES notes(filename) ON DELETE CASCADE,
    tag      TEXT NOT NULL,
    position INTEGER NOT NULL,              -- keeps the frontmatter order
    PRIMARY KEY (filename, tag)
);
CREATE INDEX IF NOT EXISTS note_tags_tag ON note_tags(tag);

CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    filename UNINDEXED,
    title,
    body,
    tokenize = 'porter unicode61'
);

CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);
INSERT INTO schema_version (version)
    SELECT 2 WHERE NOT EXISTS (SELECT 1 FROM schema_version);
"""

SORTS = {
    "updated": "n.updated_at DESC",
    "created": "n.created_at DESC",
    "title": "n.title COLLATE NOCASE ASC",
}

# The values of the `archived` column that each kind of listing covers.
ARCHIVED_FILTERS = {"exclude": "(0)", "only": "(1)", "include": "(0, 1)"}

# Placed around a search hit by SQLite, then swapped for <mark> after the note
# text has been escaped. Control characters, so note text can't imitate them.
_HIT_START, _HIT_END = "\x02", "\x03"

_HTML_HIDDEN = re.compile(
    r"<(script|style)\b[^>]*>.*?</\1\s*>|<!--.*?-->", re.IGNORECASE | re.DOTALL
)
_HTML_TAGS = re.compile(r"<[^>]+>")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


@contextmanager
def connect():
    conn = sqlite3.connect(DB_FILE, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init() -> None:
    with connect() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        version = conn.execute("SELECT version FROM schema_version").fetchone()[0]
    if version == 1:
        _migrate_to_2()


def _migrate_to_2() -> None:
    """Add the `archived` column and fill it from files that already say so.

    The version is only bumped at the end, so a run cut short starts over on the
    next start; every step is safe to repeat.
    """
    with connect() as conn:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(notes)")}
        if "archived" not in columns:
            conn.execute(
                "ALTER TABLE notes ADD COLUMN archived INTEGER NOT NULL DEFAULT 0"
            )
    # Files with no row yet are left to sync_from_disk, which dates them properly
    # (and may still have their upload dates to import from notes.json).
    rebuild(UPLOADS_DIR, indexed_only=True)
    with connect() as conn:
        conn.execute("UPDATE schema_version SET version = 2")


# --- writing -----------------------------------------------------------------


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _search_text(filename: str, text: str) -> str:
    """What full-text search sees: the words a reader would, without markup."""
    if is_markdown(filename):
        _, body = split_frontmatter(text)
    else:
        visible = _HTML_HIDDEN.sub(" ", text)
        body = html.unescape(_HTML_TAGS.sub(" ", visible))
    return body.replace(_HIT_START, " ").replace(_HIT_END, " ")


def _upsert(
    conn: sqlite3.Connection,
    filename: str,
    text: str,
    *,
    created_at: str | None = None,
    updated_at: str | None = None,
    touch: bool = True,
    html_overrides: dict | None = None,
) -> None:
    fields = note_fields(filename, text)
    old = conn.execute(
        "SELECT * FROM notes WHERE filename = ?", (filename,)
    ).fetchone()

    now = _now()
    if old:
        created_at = old["created_at"]
        if not touch:
            updated_at = updated_at or old["updated_at"]

    collection = fields["collection"]
    pinned, archived = fields["pinned"], fields["archived"]
    if not is_markdown(filename):
        # Not recorded in the file, so the row is the only copy: carry it over.
        if old:
            collection = old["collection"]
            pinned, archived = bool(old["pinned"]), bool(old["archived"])
        overrides = html_overrides or {}
        if "collection" in overrides:
            collection = (overrides["collection"] or "").strip() or None
        if "pinned" in overrides:
            pinned = bool(overrides["pinned"])
        if "archived" in overrides:
            archived = bool(overrides["archived"])
    # An archived note is never pinned, even if a hand-edited file claims both.
    pinned = pinned and not archived

    conn.execute(
        """
        INSERT INTO notes (filename, title, collection, pinned, archived, meta,
                           size_bytes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (filename) DO UPDATE SET
            title = excluded.title,
            collection = excluded.collection,
            pinned = excluded.pinned,
            archived = excluded.archived,
            meta = excluded.meta,
            size_bytes = excluded.size_bytes,
            updated_at = excluded.updated_at
        """,
        (
            filename,
            fields["title"],
            collection,
            int(pinned),
            int(archived),
            json.dumps(fields["meta"]),
            len(text.encode("utf-8")),
            created_at or now,
            updated_at or now,
        ),
    )

    conn.execute("DELETE FROM note_tags WHERE filename = ?", (filename,))
    # dict.fromkeys drops repeats (`tags: [a, a]`) and keeps the written order.
    conn.executemany(
        "INSERT INTO note_tags (filename, tag, position) VALUES (?, ?, ?)",
        [(filename, tag, i) for i, tag in enumerate(dict.fromkeys(fields["tags"]))],
    )

    conn.execute("DELETE FROM notes_fts WHERE filename = ?", (filename,))
    conn.execute(
        "INSERT INTO notes_fts (filename, title, body) VALUES (?, ?, ?)",
        (filename, fields["title"], _search_text(filename, text)),
    )


def upsert(
    filename: str,
    text: str,
    *,
    created_at: str | None = None,
    updated_at: str | None = None,
    touch: bool = True,
    html_overrides: dict | None = None,
) -> None:
    """Index `text` as the current contents of `filename`.

    `created_at` only applies to a new row. `updated_at` defaults to now;
    `touch=False` leaves an existing row's value alone, for changes that aren't
    edits to the note (pinning, filing, archiving, re-indexing).
    """
    with connect() as conn:
        # Take the write lock before reading the row we're about to replace.
        conn.execute("BEGIN IMMEDIATE")
        _upsert(
            conn,
            filename,
            text,
            created_at=created_at,
            updated_at=updated_at,
            touch=touch,
            html_overrides=html_overrides,
        )


def delete(filename: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM notes_fts WHERE filename = ?", (filename,))
        # note_tags rows go with it (ON DELETE CASCADE).
        conn.execute("DELETE FROM notes WHERE filename = ?", (filename,))


# --- reading -----------------------------------------------------------------


def _to_note(row: sqlite3.Row, tags: list[str]) -> dict:
    return {
        "filename": row["filename"],
        "title": row["title"],
        "tags": tags,
        "meta": json.loads(row["meta"]),
        "collection": row["collection"],
        "pinned": bool(row["pinned"]),
        "archived": bool(row["archived"]),
        "size_bytes": row["size_bytes"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "uploaded_at": row["created_at"],  # the name clients used before
    }


def get(filename: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM notes WHERE filename = ?", (filename,)
        ).fetchone()
        if row is None:
            return None
        tags = conn.execute(
            "SELECT tag FROM note_tags WHERE filename = ? ORDER BY position",
            (filename,),
        ).fetchall()
    return _to_note(row, [t["tag"] for t in tags])


def fts_query(user_input: str) -> str | None:
    """Turn whatever was typed into a valid FTS5 query, or None for no search.

    Every word is quoted, so `-`, `:`, `AND` and friends are searched for rather
    than read as operators. Words must all match, each as a prefix.
    """
    tokens = _CONTROL_CHARS.sub(" ", user_input).split()
    if not tokens:
        return None
    return " ".join('"' + token.replace('"', '""') + '"*' for token in tokens)


def list_notes(
    *,
    tag: str | None = None,
    collection: str | None = None,
    q: str | None = None,
    sort: str = "updated",
    archived: str = "exclude",
) -> list[dict]:
    """Notes matching every given filter. `archived` is a key of
    ARCHIVED_FILTERS.

    A search is ordered by relevance; otherwise pinned notes come first, then
    `sort`.
    """
    match = fts_query(q) if q else None
    select = "SELECT n.* FROM notes n"
    order = f"n.pinned DESC, {SORTS.get(sort, SORTS['updated'])}"
    where = [f"n.archived IN {ARCHIVED_FILTERS[archived]}"]
    params: list[str] = []

    if match:
        select = (
            "SELECT n.*, snippet(notes_fts, 2, ?, ?, '…', 12) AS snippet "
            "FROM notes_fts JOIN notes n ON n.filename = notes_fts.filename"
        )
        order = "bm25(notes_fts, 0, 5.0, 1.0)"  # a title hit outweighs a body hit
        params += [_HIT_START, _HIT_END]
        where.append("notes_fts MATCH ?")
        params.append(match)
    if tag:
        where.append(
            "EXISTS (SELECT 1 FROM note_tags t "
            "WHERE t.filename = n.filename AND t.tag = ?)"
        )
        params.append(tag)
    if collection == UNFILED:
        where.append("n.collection IS NULL")
    elif collection:
        where.append("n.collection = ?")
        params.append(collection)

    with connect() as conn:
        rows = conn.execute(
            f"{select} WHERE {' AND '.join(where)} ORDER BY {order}, n.filename",
            params,
        ).fetchall()
        tags: dict[str, list[str]] = {}
        for t in conn.execute("SELECT filename, tag FROM note_tags ORDER BY position"):
            tags.setdefault(t["filename"], []).append(t["tag"])

    notes = []
    for row in rows:
        note = _to_note(row, tags.get(row["filename"], []))
        if match:
            # Escaped so the only markup in a snippet is our own <mark>.
            note["snippet"] = (
                html.escape(row["snippet"], quote=False)
                .replace(_HIT_START, "<mark>")
                .replace(_HIT_END, "</mark>")
            )
        notes.append(note)
    return notes


def list_tags(
    *, excluding: str | None = None, archived: str = "exclude"
) -> list[dict]:
    """Every tag in use, with how many notes carry it. Only notes covered by
    `archived` count, and never the one named by `excluding`."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT t.tag, COUNT(*) AS count "
            "FROM note_tags t JOIN notes n ON n.filename = t.filename "
            # IS NOT, unlike !=, matches every row when nothing is excluded.
            "WHERE t.filename IS NOT ? "
            f"AND n.archived IN {ARCHIVED_FILTERS[archived]} "
            "GROUP BY t.tag ORDER BY count DESC, t.tag",
            (excluding,),
        ).fetchall()
    return [dict(row) for row in rows]


def known_tags(*, excluding: str | None = None) -> list[str]:
    """The vocabulary offered to the tagger, most used first. Archived notes
    count too: their tags are still the ones to reuse.

    Retagging excludes the note itself, so its old tags are only offered if some
    other note uses them too.
    """
    tags = list_tags(excluding=excluding, archived="include")
    return [row["tag"] for row in tags]


def list_collections(archived: str = "exclude") -> dict:
    """Note counts by collection, for the notes covered by `archived`. The
    `archived` count in the reply is of every archived note, whatever was asked.
    """
    covered = f"archived IN {ARCHIVED_FILTERS[archived]}"
    with connect() as conn:
        rows = conn.execute(
            "SELECT collection, COUNT(*) AS count FROM notes "
            f"WHERE collection IS NOT NULL AND {covered} GROUP BY collection "
            "ORDER BY collection COLLATE NOCASE, collection"
        ).fetchall()
        totals = conn.execute(
            "SELECT COUNT(*) AS total, SUM(collection IS NULL) AS unfiled "
            f"FROM notes WHERE {covered}"
        ).fetchone()
        (put_away,) = conn.execute(
            "SELECT COUNT(*) FROM notes WHERE archived = 1"
        ).fetchone()
    return {
        "collections": [dict(row) for row in rows],
        "unfiled": totals["unfiled"] or 0,
        "total": totals["total"],
        "archived": put_away,
    }


# --- keeping the index in step with the files --------------------------------


def _note_files(uploads_dir: Path) -> dict[str, Path]:
    return {
        path.name: path
        for path in sorted(uploads_dir.iterdir())
        if path.is_file() and path.name.lower().endswith(ALLOWED_EXTENSIONS)
    }


def _modified_at(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()


def _try_index(conn: sqlite3.Connection, path: Path, **kwargs) -> bool:
    """Index one file found on disk, skipping (and logging) one that fails: a
    single bad note must not keep the app from starting."""
    conn.execute("SAVEPOINT one_note")
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
        _upsert(conn, path.name, text, **kwargs)
    except Exception:
        conn.execute("ROLLBACK TO one_note")
        log.exception("could not index %s", path.name)
        return False
    finally:
        conn.execute("RELEASE one_note")
    return True


def _import_legacy(uploads_dir: Path) -> int:
    """One-time move from notes.json, which holds the original upload dates.

    All in one transaction: a crash part-way leaves the table empty, so the next
    start tries again instead of losing the remaining dates.
    """
    legacy = uploads_dir / LEGACY_NAME
    if not legacy.is_file():
        return 0

    files = _note_files(uploads_dir)
    imported = 0
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM notes LIMIT 1").fetchone():
            return 0
        # Unreadable JSON raises and stops startup, with the file left in place.
        for entry in json.loads(legacy.read_text(encoding="utf-8")):
            path = files.get(entry.get("filename"))
            if path is None:
                continue
            uploaded = entry.get("uploaded_at") or _modified_at(path)
            imported += _try_index(
                conn, path, created_at=uploaded, updated_at=uploaded
            )

    target = legacy.with_name(f"{LEGACY_NAME}.migrated")
    if target.exists():  # an earlier migration's copy; never overwrite it
        target = target.with_name(f"{target.name}-{datetime.now():%Y%m%d%H%M%S}")
    legacy.replace(target)
    return imported


def pending_changes(uploads_dir: Path) -> tuple[list[str], list[str]]:
    """(files missing from the index, index rows whose file is gone)."""
    on_disk = _note_files(uploads_dir).keys()
    indexed: set[str] = set()
    if DB_FILE.exists():  # connecting would create it
        with connect() as conn:
            indexed = {row[0] for row in conn.execute("SELECT filename FROM notes")}
    return sorted(on_disk - indexed), sorted(indexed - on_disk)


def sync_from_disk(uploads_dir: Path) -> dict:
    """Bring the index in line with the files. Run at startup, after init().

    Only adds and removes: a file edited by hand needs `reindex.py --rebuild`.
    """
    imported = _import_legacy(uploads_dir)
    missing, stale = pending_changes(uploads_dir)

    added = 0
    for name in missing:
        path = uploads_dir / name
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            modified = _modified_at(path)
            added += _try_index(conn, path, created_at=modified, updated_at=modified)
    for name in stale:
        delete(name)

    log.info(
        "note index synced: %d imported, %d added, %d removed",
        imported,
        added,
        len(stale),
    )
    return {"imported": imported, "added": added, "removed": len(stale)}


def rebuild(uploads_dir: Path, *, indexed_only: bool = False) -> int:
    """Re-read every file into its row, keeping the row's timestamps.

    `indexed_only` passes over files that don't have a row yet.
    """
    files = _note_files(uploads_dir)
    if indexed_only:
        for name in pending_changes(uploads_dir)[0]:
            del files[name]

    count = 0
    for path in files.values():
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # created_at only applies if the file has no row yet.
            count += _try_index(
                conn, path, created_at=_modified_at(path), touch=False
            )
    return count
