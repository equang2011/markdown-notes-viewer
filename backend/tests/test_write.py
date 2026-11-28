"""Writing note files so that a failure never leaves one half-written."""

import os
import stat
from pathlib import Path

import pytest


@pytest.fixture
def main(client):
    import main

    return main


def test_every_write_uses_its_own_temp_file(main, uploads, monkeypatch):
    sources = []
    replace = os.replace

    def spy(source, target):
        sources.append(Path(source))
        replace(source, target)

    monkeypatch.setattr(main.os, "replace", spy)
    main.write_file_atomic(uploads / "a.md", b"one")
    main.write_file_atomic(uploads / "a.md", b"two")

    assert (uploads / "a.md").read_bytes() == b"two"
    assert sources[0] != sources[1]
    # Beside the note, so the final rename never crosses filesystems.
    assert [source.parent for source in sources] == [uploads, uploads]
    assert list(uploads.glob("*.tmp")) == []


def test_a_failed_write_keeps_the_note_and_leaves_no_temp_file(
    main, uploads, monkeypatch
):
    note = uploads / "a.md"
    note.write_bytes(b"original")
    before = sorted(uploads.iterdir())

    def fail(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(main.os, "replace", fail)
    with pytest.raises(OSError):
        main.write_file_atomic(note, b"replacement")

    assert note.read_bytes() == b"original"
    assert sorted(uploads.iterdir()) == before


@pytest.mark.skipif(os.name == "nt", reason="Windows has no permission bits")
def test_notes_are_not_left_private_to_the_app(main, uploads):
    main.write_file_atomic(uploads / "a.md", b"x")
    assert stat.S_IMODE((uploads / "a.md").stat().st_mode) == 0o644
