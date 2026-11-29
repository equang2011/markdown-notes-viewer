"""Archiving: hiding a note without deleting it, and always reversibly."""

import json
import os
import sqlite3

import pytest
from conftest import PASSWORD, tick
from test_notes import listed, raw, save

REFUSAL = {"detail": "Unarchive the note before pinning it"}


def patch(client, filename: str, **changes):
    return client.patch(f"/notes/{filename}", json=changes)


def archive(client, filename: str) -> dict:
    response = patch(client, filename, archived=True)
    assert response.status_code == 200, response.text
    return response.json()


def get(client, filename: str) -> dict:
    return client.get(f"/notes/{filename}").json()


def tags(client, **params) -> dict[str, int]:
    return {t["tag"]: t["count"] for t in client.get("/tags", params=params).json()}


def collections(client, **params) -> dict:
    """The /collections reply, with the per-collection counts as a dict."""
    reply = client.get("/collections", params=params).json()
    reply["collections"] = {
        c["collection"]: c["count"] for c in reply["collections"]
    }
    return reply


# --- the file and the index --------------------------------------------------


def test_archiving_markdown_writes_the_file_and_unpins(client, upload, uploads):
    before = upload(
        "a.md",
        "---\ntags: [t]\ncollection: Work\npinned: true\nowner: me\n---\n\n"
        "# Title\n\nbody\n",
    )
    tick()

    note = archive(client, "a.md")

    assert (note["archived"], note["pinned"]) == (True, False)
    kept = ("title", "tags", "collection", "meta", "created_at", "updated_at")
    assert {key: note[key] for key in kept} == {key: before[key] for key in kept}
    assert (uploads / "a.md").read_text() == (
        "---\ntags: [t]\ncollection: Work\nowner: me\narchived: true\n---\n\n"
        "# Title\n\nbody\n"
    )

    note = patch(client, "a.md", archived=False).json()

    assert (note["archived"], note["pinned"]) == (False, False)
    assert note["updated_at"] == before["updated_at"]
    assert (uploads / "a.md").read_text() == (
        "---\ntags: [t]\ncollection: Work\nowner: me\n---\n\n# Title\n\nbody\n"
    )


def test_unarchiving_removes_a_block_that_only_said_archived(client, upload, uploads):
    upload("a.md", "# A\n\nbody\n")

    archive(client, "a.md")
    assert (uploads / "a.md").read_text() == (
        "---\narchived: true\n---\n\n# A\n\nbody\n"
    )

    patch(client, "a.md", archived=False)
    assert (uploads / "a.md").read_text() == "# A\n\nbody\n"


def test_unarchiving_a_note_that_is_not_archived_leaves_the_file(
    client, upload, uploads
):
    data = b"# A\r\n\r\nbody\r\n"
    upload("a.md", data)
    assert patch(client, "a.md", archived=False).status_code == 200
    assert (uploads / "a.md").read_bytes() == data


def test_an_unarchived_note_returns_to_its_place(client, upload):
    for name in ("first.md", "second.md", "third.md"):
        upload(name, "x\n")
        tick()

    archive(client, "second.md")
    assert listed(client) == ["third.md", "first.md"]
    tick()
    patch(client, "second.md", archived=False)

    assert listed(client) == ["third.md", "second.md", "first.md"]


def test_html_archive_state_lives_in_the_index(client, upload, start, uploads):
    data = b"<h1>Page</h1><p>zebra</p>"
    before = upload("a.html", data)
    patch(client, "a.html", pinned=True, collection="Work")
    tick()

    note = archive(client, "a.html")

    assert (note["archived"], note["pinned"], note["collection"]) == (
        True,
        False,
        "Work",
    )
    assert note["updated_at"] == before["updated_at"]
    assert (uploads / "a.html").read_bytes() == data

    import db

    assert db.rebuild(uploads) == 1  # re-reading the file keeps it
    patch(client, "a.html", collection="Other")  # as does changing something else
    client = start()  # and a restart
    assert get(client, "a.html")["archived"] is True
    assert listed(client) == []

    note = patch(client, "a.html", archived=False).json()

    assert (note["archived"], note["pinned"], note["collection"]) == (
        False,
        False,
        "Other",
    )
    import db

    db.rebuild(uploads)
    assert get(client, "a.html")["archived"] is False
    assert (uploads / "a.html").read_bytes() == data


def test_a_file_that_says_both_is_archived_and_not_pinned(upload):
    note = upload("a.md", "---\npinned: true\narchived: yes\n---\n\nx\n")
    assert (note["archived"], note["pinned"], note["meta"]) == (True, False, {})


def test_a_note_that_is_not_utf8_is_not_rewritten(client, upload, uploads):
    data = b"# Caf\xe9\n"
    upload("latin.md", data)

    assert patch(client, "latin.md", archived=True).status_code == 400

    assert (uploads / "latin.md").read_bytes() == data
    assert listed(client) == ["latin.md"]


@pytest.mark.parametrize("value", [None, "maybe", [True]])
def test_archived_must_be_true_or_false(client, upload, uploads, value):
    upload("a.md", "# A\n")
    assert patch(client, "a.md", archived=value).status_code == 422
    assert (uploads / "a.md").read_text() == "# A\n"


# --- pinning -----------------------------------------------------------------


@pytest.mark.parametrize("name", ["a.md", "a.html"])
@pytest.mark.parametrize(
    "changes",
    [
        {"pinned": True},
        {"pinned": True, "archived": True},
        {"pinned": True, "collection": "Work"},
    ],
    ids=["pin", "pin-and-archive", "pin-and-file"],
)
def test_an_archived_note_cannot_be_pinned(client, upload, uploads, name, changes):
    upload(name, "# A\n")
    archive(client, name)
    data = (uploads / name).read_bytes()

    response = patch(client, name, **changes)

    assert (response.status_code, response.json()) == (400, REFUSAL)
    note = get(client, name)
    assert (note["pinned"], note["archived"], note["collection"]) == (False, True, None)
    assert (uploads / name).read_bytes() == data


def test_archiving_and_pinning_in_one_request_is_refused(client, upload, uploads):
    upload("a.md", "# A\n")

    response = patch(client, "a.md", archived=True, pinned=True)

    assert (response.status_code, response.json()) == (400, REFUSAL)
    assert (uploads / "a.md").read_text() == "# A\n"


@pytest.mark.parametrize("name", ["a.md", "a.html"])
def test_unarchiving_and_pinning_together_is_allowed(client, upload, name):
    upload(name, "# A\n")
    archive(client, name)

    response = patch(client, name, archived=False, pinned=True)

    assert response.status_code == 200
    assert (response.json()["archived"], response.json()["pinned"]) == (False, True)


def test_an_archived_note_can_still_be_unpinned_and_filed(client, upload):
    upload("a.md", "# A\n")
    archive(client, "a.md")

    response = patch(client, "a.md", pinned=False, collection="Work")

    assert response.status_code == 200
    note = response.json()
    assert (note["archived"], note["collection"]) == (True, "Work")


# --- listings ----------------------------------------------------------------


@pytest.fixture
def library(client, upload):
    """One live note and three archived ones."""
    upload(
        "live.md",
        "---\ntags: [shared, live]\ncollection: Work\n---\n\n# Live\n\nzebra\n",
    )
    upload(
        "old.md", "---\ntags: [shared, old]\ncollection: Work\n---\n\n# Old\n\nzebra\n"
    )
    upload("shelf.md", "---\ntags: [old]\ncollection: Past\n---\n\n# Shelf\n\nhorse\n")
    upload("loose.md", "# Loose\n\nzebra\n")
    for name in ("old.md", "shelf.md", "loose.md"):
        archive(client, name)
    return client


@pytest.mark.parametrize("params", [{}, {"archived": "exclude"}])
def test_archived_notes_are_hidden_by_default(library, params):
    assert listed(library, **params) == ["live.md"]
    assert listed(library, q="zebra", **params) == ["live.md"]
    assert listed(library, q="horse", **params) == []
    assert listed(library, tag="old", **params) == []
    assert listed(library, collection="Past", **params) == []
    assert listed(library, collection="__unfiled__", **params) == []
    assert tags(library, **params) == {"shared": 1, "live": 1}
    assert collections(library, **params) == {
        "collections": {"Work": 1},
        "unfiled": 0,
        "total": 1,
        "archived": 3,
    }


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({}, {"old.md", "shelf.md", "loose.md"}),
        ({"q": "zebra"}, {"old.md", "loose.md"}),
        ({"tag": "old"}, {"old.md", "shelf.md"}),
        ({"tag": "shared"}, {"old.md"}),
        ({"tag": "live"}, set()),
        ({"collection": "Work"}, {"old.md"}),
        ({"collection": "__unfiled__"}, {"loose.md"}),
        ({"tag": "old", "collection": "Work", "q": "zebra"}, {"old.md"}),
        ({"tag": "old", "collection": "Past", "q": "zebra"}, set()),
    ],
)
def test_only_archived_notes_are_listed_and_searched(library, filters, expected):
    assert set(listed(library, archived="only", **filters)) == expected


def test_a_search_of_the_archive_still_marks_its_hits(library):
    reply = library.get("/notes", params={"archived": "only", "q": "horse"}).json()
    assert "<mark>horse</mark>" in reply[0]["snippet"]


def test_counts_of_only_the_archived_notes(library):
    assert tags(library, archived="only") == {"old": 2, "shared": 1}
    assert collections(library, archived="only") == {
        "collections": {"Past": 1, "Work": 1},
        "unfiled": 1,
        "total": 3,
        "archived": 3,
    }


def test_include_covers_every_note(library):
    assert len(listed(library, archived="include")) == 4
    assert set(listed(library, archived="include", q="zebra")) == {
        "live.md",
        "old.md",
        "loose.md",
    }
    assert tags(library, archived="include") == {"old": 2, "shared": 2, "live": 1}
    assert collections(library, archived="include") == {
        "collections": {"Past": 1, "Work": 2},
        "unfiled": 1,
        "total": 4,
        "archived": 3,
    }


@pytest.mark.parametrize("path", ["/notes", "/tags", "/collections"])
@pytest.mark.parametrize("value", ["true", "", "ONLY"])
def test_other_archived_filters_are_rejected(client, path, value):
    assert client.get(path, params={"archived": value}).status_code == 422


def test_the_tagger_is_still_offered_an_archived_notes_tags(
    client, upload, monkeypatch
):
    import db
    import tagger

    upload("a.md", "---\ntags: [shelved]\n---\n\nx\n")
    archive(client, "a.md")
    offered = []
    monkeypatch.setattr(tagger, "suggest", lambda body, known: offered.append(known))

    upload("new.md", "# New\n")

    assert db.known_tags() == ["shelved"]
    assert offered == [["shelved"]]


# --- direct access -----------------------------------------------------------


def test_an_archived_note_can_be_read_edited_and_deleted(client, upload, uploads):
    upload("a.md", "# A\n")
    archive(client, "a.md")

    served = client.get("/notes/a.md")
    assert served.status_code == 200
    assert (served.json()["archived"], served.json()["content"]) == (True, "# A\n")
    opened = raw(client, "a.md")
    assert opened["content"] == "---\narchived: true\n---\n\n# A\n"

    edited = save(client, "a.md", opened["content"].replace("# A", "# Edited"))

    assert edited.status_code == 200
    assert edited.json()["archived"] is True
    assert listed(client, archived="only", q="edited") == ["a.md"]

    deleted = client.delete(f"/notes/a.md?password={PASSWORD}")

    assert deleted.status_code == 200
    assert not (uploads / "a.md").exists()
    assert collections(client)["archived"] == 0


def test_retag_keeps_a_note_archived(client, upload, uploads, monkeypatch):
    import tagger

    upload("a.md", "---\ntags: [old]\n---\n\nx\n")
    archive(client, "a.md")
    monkeypatch.setattr(
        tagger, "suggest", lambda body, known: {"title": None, "tags": ["new"]}
    )

    response = client.post(f"/notes/a.md/retag?password={PASSWORD}")

    assert response.status_code == 200
    assert (response.json()["tags"], response.json()["archived"]) == (["new"], True)
    assert "archived: true\n" in (uploads / "a.md").read_text()


def test_removing_the_line_in_the_editor_unarchives(client, upload):
    upload("a.md", "# A\n")
    archive(client, "a.md")

    assert save(client, "a.md", "# A\n").json()["archived"] is False
    assert listed(client) == ["a.md"]


@pytest.mark.parametrize(
    ("block", "change"),
    [
        ("", {"archived": True}),
        ("---\narchived: true\n---\n\n", {"archived": False}),
    ],
    ids=["archive", "unarchive"],
)
def test_archiving_makes_an_open_editor_stale(client, upload, uploads, block, change):
    upload("a.md", f"{block}# A\n")
    opened = raw(client, "a.md")["hash"]
    assert patch(client, "a.md", **change).status_code == 200
    changed = (uploads / "a.md").read_bytes()

    assert save(client, "a.md", "# Old copy\n", base=opened).status_code == 409
    assert (uploads / "a.md").read_bytes() == changed


# --- upgrading the index -----------------------------------------------------

# The schema as the first version of the index created it.
VERSION_1 = """
CREATE TABLE IF NOT EXISTS notes (
    filename    TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    collection  TEXT,                       -- NULL = unfiled
    pinned      INTEGER NOT NULL DEFAULT 0,
    meta        TEXT NOT NULL DEFAULT '{}', -- JSON object
    size_bytes  INTEGER NOT NULL,
    created_at  TEXT NOT NULL,              -- ISO 8601 UTC
    updated_at  TEXT NOT NULL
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
    SELECT 1 WHERE NOT EXISTS (SELECT 1 FROM schema_version);
"""

CREATED = "2026-08-01T10:00:00+00:00"
UPDATED = "2026-09-01T10:00:00+00:00"


def database(uploads, sql: str, rows=()) -> list:
    conn = sqlite3.connect(uploads / "notes.db")
    try:
        with conn:
            if rows:
                conn.executemany(sql, rows)
                return []
            return conn.execute(sql).fetchall()
    finally:
        conn.close()


def schema(uploads) -> tuple[int, list[str]]:
    ((version,),) = database(uploads, "SELECT version FROM schema_version")
    columns = [row[1] for row in database(uploads, "PRAGMA table_info(notes)")]
    return version, columns


def version_1_library(uploads, rows: list[tuple]) -> None:
    """A database as the old code left it, holding `rows` of
    (filename, title, collection, pinned, meta)."""
    for path in uploads.glob("notes.db*"):
        path.unlink()
    conn = sqlite3.connect(uploads / "notes.db")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(VERSION_1)
    with conn:
        conn.executemany(
            "INSERT INTO notes VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
            [(*row, CREATED, UPDATED) for row in rows],
        )
    conn.close()


@pytest.fixture
def old_library(uploads):
    # The old code didn't know `archived`, so it showed it as an ordinary field.
    (uploads / "hand.md").write_text(
        "---\narchived: true\npinned: true\n---\n\n# Hand\n"
    )
    (uploads / "plain.md").write_text("---\npinned: true\n---\n\n# Plain\n")
    (uploads / "page.html").write_text("<h1>Page</h1>")
    version_1_library(
        uploads,
        [
            ("hand.md", "Hand", None, 1, '{"archived": "true"}'),
            ("plain.md", "Plain", None, 1, "{}"),
            ("page.html", "Page", "Kept", 1, "{}"),
        ],
    )
    assert schema(uploads)[0] == 1
    assert "archived" not in schema(uploads)[1]


def check_upgraded(client, uploads) -> None:
    version, columns = schema(uploads)
    assert version == 2
    assert columns.count("archived") == 1

    reply = client.get("/notes", params={"archived": "include"}).json()
    notes = {note["filename"]: note for note in reply}
    state = {
        name: (note["archived"], note["pinned"], note["collection"], note["meta"])
        for name, note in notes.items()
    }
    assert state == {
        "hand.md": (True, False, None, {}),
        "plain.md": (False, True, None, {}),
        "page.html": (False, True, "Kept", {}),
    }
    for note in notes.values():
        assert (note["created_at"], note["updated_at"]) == (CREATED, UPDATED)
    assert listed(client, archived="only") == ["hand.md"]


def test_a_version_1_database_is_upgraded(old_library, start, uploads):
    client = start()
    check_upgraded(client, uploads)

    import db

    db.init()
    db.init()
    check_upgraded(start(), uploads)


def test_a_new_database_starts_at_version_2(client, uploads):
    version, columns = schema(uploads)
    assert version == 2 and "archived" in columns


def test_an_upgrade_stopped_after_adding_the_column_finishes(
    old_library, start, uploads
):
    database(
        uploads,
        "ALTER TABLE notes ADD COLUMN archived INTEGER NOT NULL DEFAULT 0",
    )

    check_upgraded(start(), uploads)


def test_an_upgrade_that_fails_is_tried_again(start, uploads, monkeypatch, request):
    client = start()  # loads the app's modules
    request.getfixturevalue("old_library")  # then swap in the old database
    import db

    def stop(*args, **kwargs):
        raise RuntimeError("stopped part-way")

    with monkeypatch.context() as broken:
        broken.setattr(db, "rebuild", stop)
        with pytest.raises(RuntimeError):
            db.init()
    assert schema(uploads)[0] == 1

    db.init()

    check_upgraded(client, uploads)


def test_the_upgrade_leaves_new_and_missing_files_to_the_startup_sync(
    start, uploads
):
    (uploads / "added.md").write_text("---\narchived: true\n---\n\nx\n")
    os.utime(uploads / "added.md", (0, 0))
    version_1_library(uploads, [("gone.md", "Gone", None, 0, "{}")])

    client = start()

    assert listed(client, archived="include") == ["added.md"]
    note = get(client, "added.md")
    assert note["archived"] is True
    assert note["created_at"] == note["updated_at"] == "1970-01-01T00:00:00+00:00"


def test_upgrading_an_empty_database_still_imports_notes_json(start, uploads):
    # What a first start leaves behind if it stopped on an unreadable notes.json.
    (uploads / "a.md").write_text("# A\n")
    (uploads / "notes.json").write_text(
        json.dumps([{"filename": "a.md", "uploaded_at": CREATED}])
    )
    version_1_library(uploads, [])

    client = start()

    assert get(client, "a.md")["created_at"] == CREATED
    assert schema(uploads)[0] == 2
