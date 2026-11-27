"""Check or rebuild the index in notes.db from the files on disk.

    python reindex.py            # dry run: report what reconcile would add/remove
    python reindex.py --rebuild  # re-upsert every file (titles, tags, search)

Startup only adds and removes notes, so use --rebuild after changing note files
by hand. Dates already in the index are kept.

Run it where UPLOADS_DIR points at the real data (on Railway: `railway ssh`,
then run it from /app).
"""

import argparse

import db
from config import UPLOADS_DIR


def dry_run() -> None:
    if (UPLOADS_DIR / db.LEGACY_NAME).is_file():
        print(f"{db.LEGACY_NAME} is present: imported if the index is still empty.")

    missing, stale = db.pending_changes(UPLOADS_DIR)
    for name in missing:
        print(f"would add:    {name}")
    for name in stale:
        print(f"would remove: {name}")
    print(f"{len(missing)} to add, {len(stale)} to remove. Nothing was changed.")


def rebuild() -> None:
    db.init()
    synced = db.sync_from_disk(UPLOADS_DIR)
    count = db.rebuild(UPLOADS_DIR)
    print(
        f"{synced['imported']} imported, {synced['added']} added, "
        f"{synced['removed']} removed, {count} re-indexed."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--rebuild", action="store_true", help="re-index every note file"
    )
    if parser.parse_args().rebuild:
        rebuild()
    else:
        dry_run()
