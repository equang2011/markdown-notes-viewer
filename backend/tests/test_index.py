"""The index as something rebuildable from the files: migration, startup
reconcile and rebuild."""

import json
import os

import pytest
from conftest import tick


def by_name(client) -> dict[str, dict]:
    return {note["filename"]: note for note in client.get("/notes").json()}


def write_legacy(uploads, entries: list[dict]) -> None:
    (uploads / "notes.json").write_text(json.dumps(entries), encoding="utf-8")


def drop_database(uploads) -> None:
    for path in uploads.glob("notes.db*"):
        path.unlink()


def test_migration_keeps_upload_dates(start, uploads):
    old, new = "2026-08-01T10:00:00+00:00", "2026-08-02T10:00:00+00:00"
    (uploads / "old.md").write_text("# Old\n")
    (uploads / "new.html").write_text("<h1>New</h1>")
    (uploads / "unlisted.md").write_text("# Unlisted\n")
    os.utime(uploads / "unlisted.md", (0, 0))
    write_legacy(
        uploads,
        [
            {"filename": "old.md", "uploaded_at": old},
            {"filename": "new.html", "uploaded_at": new},
            {"filename": "gone.md", "uploaded_at": new},
            {"filename": "../outside.md", "uploaded_at": new},
        ],
    )
    (uploads.parent / "outside.md").write_text("# Outside\n")

    client = start()

    notes = by_name(client)
    assert set(notes) == {"old.md", "new.html", "unlisted.md"}
    assert (notes["old.md"]["created_at"], notes["old.md"]["updated_at"]) == (old, old)
    assert notes["new.html"]["created_at"] == new
    assert notes["unlisted.md"]["created_at"] == "1970-01-01T00:00:00+00:00"
    assert list(notes) == ["new.html", "old.md", "unlisted.md"]  # newest first
    assert not (uploads / "notes.json").exists()
    assert (uploads / "notes.json.migrated").exists()


def test_migration_never_overwrites_an_earlier_backup(start, uploads):
    (uploads / "notes.json.migrated").write_text("earlier")
    write_legacy(uploads, [])

    start()

    assert (uploads / "notes.json.migrated").read_text() == "earlier"
    assert len(list(uploads.glob("notes.json.migrated-*"))) == 1


def test_migration_is_skipped_once_notes_exist(client, upload, start, uploads):
    upload("a.md", "# A\n")
    write_legacy(uploads, [{"filename": "a.md", "uploaded_at": "2000-01-01"}])

    client = start()

    assert by_name(client)["a.md"]["created_at"] != "2000-01-01"
    assert (uploads / "notes.json").exists()


def test_unreadable_legacy_file_stops_startup_and_is_kept(start, uploads):
    (uploads / "a.md").write_text("# A\n")
    (uploads / "notes.json").write_text("{ not json")

    with pytest.raises(json.JSONDecodeError):
        start()

    assert (uploads / "notes.json").read_text() == "{ not json"


def test_rebuild_after_deleting_the_database(client, upload, start, uploads):
    upload("a.md", "---\ntags: [x, y]\ncollection: C\npinned: true\n---\n\n# A\n")
    upload("b.md", "# B\n\nzebra\n")
    upload("c.html", "<title>C page</title>")
    keys = ("title", "tags", "meta", "collection", "pinned", "size_bytes")

    def snapshot(client):
        return {
            name: {key: note[key] for key in keys}
            for name, note in by_name(client).items()
        }

    before = snapshot(client)
    drop_database(uploads)

    import db

    db.init()
    assert db.sync_from_disk(uploads) == {"imported": 0, "added": 3, "removed": 0}

    assert snapshot(client) == before
    assert [n["filename"] for n in db.list_notes(q="zebra")] == ["b.md"]


def test_restart_adds_and_removes_files(client, upload, start, uploads):
    upload("a.md", "# A\n")
    (uploads / "a.md").unlink()
    (uploads / "b.md").write_text("# B\n")
    (uploads / "SHOUTY.MD").write_text("# Shouty\n")
    (uploads / "ignored.txt").write_text("x")
    (uploads / "half.md.tmp").write_text("x")
    (uploads / "folder.md").mkdir()

    for _ in range(2):  # a second start must not drop anything
        assert set(by_name(start())) == {"b.md", "SHOUTY.MD"}


def test_awkward_files_do_not_stop_startup(start, uploads):
    (uploads / "latin.md").write_bytes(b"# Caf\xe9\n")
    (uploads / "date.md").write_text("---\nd: 2026-13-45\n---\n\nx\n")
    (uploads / "deep.md").write_text("---\na: " + "[" * 5000 + "\n---\n\nx\n")
    (uploads / "tags.md").write_text("---\ntags: [a, a]\n---\n\nx\n")
    # A lone surrogate parses as YAML but SQLite refuses to store it.
    (uploads / "bad.md").write_text('---\ntitle: "\\uD800"\n---\n\nx\n')

    client = start()

    assert set(by_name(client)) == {"latin.md", "date.md", "deep.md", "tags.md"}
    assert client.get("/notes", params={"q": "x"}).status_code == 200


def test_rebuild_picks_up_hand_edits_and_keeps_dates(client, upload, uploads):
    before = upload("a.md", "# Before\n")
    upload("b.html", "<h1>B</h1>")
    client.patch("/notes/b.html", json={"collection": "Kept", "pinned": True})
    (uploads / "a.md").write_text("---\ntags: [hand]\n---\n\n# After\n")
    tick()

    import db

    assert db.rebuild(uploads) == 2

    notes = by_name(client)
    assert (notes["a.md"]["title"], notes["a.md"]["tags"]) == ("After", ["hand"])
    assert notes["a.md"]["created_at"] == before["created_at"]
    assert notes["a.md"]["updated_at"] == before["updated_at"]
    assert (notes["b.html"]["collection"], notes["b.html"]["pinned"]) == ("Kept", True)
    assert [n["filename"] for n in db.list_notes(q="after")] == ["a.md"]
    assert db.list_notes(q="before") == []
