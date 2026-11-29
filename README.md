# Markdown Notes Viewer

Minimal personal markdown notes app. Write notes or upload `.md` / `.html` files, organize them into collections, search them, and read them rendered.

## Backend (FastAPI)

```
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Runs at http://localhost:8000. Notes land in `backend/uploads/`, with their index beside them (see [Storage](#storage)).

Tests:

```
cd backend
pip install -r requirements-dev.txt
pytest -q
```

## Frontend (React + Vite)

```
cd frontend
npm install
npm run dev
```

Runs at http://localhost:5173.

## Frontmatter and tags

A `.md` note may begin with an optional YAML frontmatter block:

```
---
title: Broadcasting
tags: [numpy, core]
collection: Study
pinned: true
prereqs: [NP-01, NP-02]
minutes: 75
---

# Broadcasting
...
```

- `title` is the name shown in the list. Defaults to the first `# heading`,
  then the filename.
- `tags` drives the tag filter in the sidebar. Also accepts a plain
  comma-separated string (`tags: dinner, quick`).
- `collection` files the note, like a folder. One per note, no nesting; leave it
  out for "Unfiled".
- `pinned` keeps the note at the top of the list. `true`, `yes` and `"1"` pin
  it; anything else doesn't.
- `archived` hides the note without deleting it (see below). It takes the same
  values as `pinned`.
- **Any other key is kept** and shown as a small field table on the note page.
  The app doesn't interpret these, so a note can carry whatever structure it
  wants (lesson prerequisites, ticket IDs, status) without a schema change.

Notes without a block work exactly as before, as do malformed blocks — they're
left as ordinary content. The block is stripped when the note is rendered but
stays in the stored file, which remains the source of truth. The editor shows
the whole file, block included. Pinning, filing or archiving a note from the app
rewrites its block, which keeps every key but drops YAML comments and may
reformat values. Frontmatter is parsed for `.md` only, not `.html`.

**Archiving** puts a note away, and is always reversible. An archived note is
left out of the list, search and the sidebar's collection and tag counts; the
**Archived** entry in the sidebar shows those notes instead, with search and
counts of their own. Archiving unpins, and an archived note can't be pinned. It
doesn't change the updated date, so an unarchived note returns to its old place.
It needs no password, and the note can still be opened, copied, edited, retagged
and deleted. `.md` notes record it as `archived: true`; `.html` notes keep it in
the database only. The automatic tagger still reuses archived notes' tags.

If a note's file changed after you opened it (an edit, retag, pin, archive or
move between collections), saving is refused and the editor offers to reload;
your text stays in the box until you do.

## Automatic tagging

When a `.md` file is uploaded, or a new note is written in the app, **without** a
frontmatter block, the backend asks an LLM gateway for a title and tags, writes
the block into the file, and saves it. Notes that already declare their own
frontmatter are never touched, editing a note never tags it, and `.html` files
are never sent.

A note's own `# heading` is its title. The model's title is written (as a
`title:` line) only when there is no heading. A `title:` line wins over any
heading; to make the list follow the heading, delete that line in the editor.

Set `GATEWAY_API_KEY` to enable it — with no key, notes are saved exactly as
written.

| Variable              | Default                                                        |
| --------------------- | -------------------------------------------------------------- |
| `GATEWAY_API_KEY`     | *(unset — tagging disabled)*                                     |
| `GATEWAY_URL`         | `https://llm-gateway-production-b085.up.railway.app/invoke`      |
| `TAGGER_MODEL`        | `deepseek/deepseek-v4-flash-0731`                                |
| `TAGGER_TIMEOUT`      | `20` (seconds)                                                   |
| `ENABLE_AUTO_TAGGING` | `1` — set to `0` to turn tagging off while keeping the key set   |

Design points worth knowing:

- **Fail-open.** Any gateway failure — timeout, 401, 502, unparseable reply —
  logs a line and saves the note untagged. Tagging never costs you an upload.
- **Tag vocabulary is fed back in.** Tags already in use are passed to the model
  with an instruction to reuse them, so the tag list converges instead of
  fragmenting into `numpy` / `NumPy` / `np-arrays`. Tags are normalized to
  lowercase-kebab and capped at 5.
- **Client-side timeout is enforced here.** The gateway has a known gap where a
  hung call isn't bounded, so `TAGGER_TIMEOUT` is the real limit. The call runs
  in a threadpool so it can't block the event loop.
- Only `title` and `tags` are generated. Structural fields like `prereqs` stay
  hand-authored — the model would invent them.
- The gateway's env vars are read at import time; restart after changing them.

## Storage

The `.md` and `.html` files in `UPLOADS_DIR` are the source of truth.
`notes.db`, a SQLite file next to them, is only an index of those files: it
powers the list, the filters and full-text search.

**Deleting `notes.db` is safe.** Stop the app, delete `notes.db` (plus
`notes.db-wal` and `notes.db-shm` if present) and start it again; the index is
rebuilt from the files. Only what the files don't record is lost:

- each note's created date, which becomes the file's modification time (the
  updated date comes from that too);
- the collection, pin and archived state of **`.html` notes**, which have no
  frontmatter, so they exist only in the database. Markdown notes keep theirs in
  the file.

On startup the app indexes files it hasn't seen and forgets files that are gone.
It doesn't notice a file that was changed by hand; for that, or after an
interrupted save, use `reindex.py`:

```
cd backend
python reindex.py            # dry run: report what would be added or removed
python reindex.py --rebuild  # re-read every file (titles, tags, search)
```

`--rebuild` keeps the dates already in the index. Run it with `UPLOADS_DIR`
pointing at the real data.

**Upgrading from `notes.json`:** the first start with an empty index imports the
original upload dates from `notes.json`, then renames it to
`notes.json.migrated`. Keep that file. Going back to an older version means
renaming it to `notes.json` again, and notes added since won't be listed there.

## Notes

- Only `.md` and `.html` files are accepted.
- In dev, the backend must be running on port 8000 (frontend hits it directly via `frontend/src/api.js`).

## Deploy to Railway

The `Dockerfile` builds the frontend and serves it from FastAPI as one container — one Railway service, no separate frontend deploy.

1. Push this repo to GitHub, then in Railway: **New Project → Deploy from GitHub repo**. Railway auto-detects the `Dockerfile`.
2. Add a **Volume** to the service, mounted at `/app/uploads`.
3. Add an environment variable: `UPLOADS_DIR=/app/uploads` (points the app at the volume instead of the container's ephemeral disk).
4. Deploy. Railway sets `PORT` automatically; the Dockerfile's `CMD` already binds to it.

To keep strangers out, set `SITE_PASSWORD` to a PIN of **digits only** (6 recommended). Visitors see a phone-style keypad lock screen; a correct PIN sets a 30-day session cookie. The data routes (`/notes`, `/tags`, `/collections`) are refused without the cookie, and 5 wrong guesses lock that address out for a minute. Unset, the site is open. Changing the PIN signs everyone out. `DELETE_PASSWORD` additionally gates deleting and retagging.

**Set `SITE_PASSWORD` on any public deployment.** Editing, pinning, filing and archiving need no `DELETE_PASSWORD`, so on an open site anyone can overwrite your notes.

For local dev leave `SITE_PASSWORD` unset: the Vite dev server and backend are on different origins, so the cookie won't be sent.

No extra service is needed: the notes and `notes.db` both live on the `/app/uploads` volume and persist across redeploys. Don't scale this service to multiple replicas — SQLite is a file on that one volume, and the app assumes a single process writes both it and the notes.
