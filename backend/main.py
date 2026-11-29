import hashlib
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import auth
import db
import frontmatter
import tagger
import titles
from config import BASE_DIR, UPLOADS_DIR
from notefields import ALLOWED_EXTENSIONS, is_markdown

STATIC_DIR = BASE_DIR / "static"
DELETE_PASSWORD = os.environ.get("DELETE_PASSWORD", "")
MAX_SLUG_LENGTH = 60
# Which notes a listing covers; the keys of db.ARCHIVED_FILTERS.
ArchivedFilter = Literal["exclude", "only", "include"]

db.init()
db.sync_from_disk(UPLOADS_DIR)

app = FastAPI(title="Markdown Notes Viewer")

app.include_router(auth.router)
app.middleware("http")(auth.require_session)

# Added after the auth middleware so it sits outside it and CORS headers still
# reach 401 responses.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ComposeBody(BaseModel):
    content: str
    collection: str | None = None


class EditBody(BaseModel):
    content: str
    base_hash: str  # the `hash` of the file the editor's text came from


class PatchBody(BaseModel):
    """Only the keys actually sent are applied (see model_fields_set), so
    `{"collection": null}` unfiles a note while `{}` changes nothing."""

    collection: str | None = None
    pinned: bool = False
    archived: bool = False


def autotag(text: str, known_tags: list[str]) -> str | None:
    """Prepend an LLM-suggested frontmatter block to an untagged markdown note.

    The model's title is only used for a note with no heading: a `title:` line
    would win over the heading, and editing the heading would then do nothing.

    Returns the rewritten text, or None to leave the note exactly as written —
    which is also what happens on any gateway failure.
    """
    fields, body = frontmatter.split_frontmatter(text)
    if fields:
        return None  # the note already declares its own metadata; don't touch it

    suggestion = tagger.suggest(body, known_tags)
    if suggestion is None:
        return None

    block = {k: v for k, v in suggestion.items() if v}
    if titles.from_markdown(body):
        block.pop("title", None)
    return frontmatter.dump(block, body) if block else None


# --- files -------------------------------------------------------------------


def write_file_atomic(path: Path, data: bytes) -> None:
    """Replace `path` in one step, so a crash can't leave half a note behind.

    The temp file gets a name of its own, so two writes can't share one, and sits
    beside the note because os.replace can't move across filesystems.
    """
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False)
    try:
        with tmp:
            tmp.write(data)
        # Temp files start out private to their owner; notes shouldn't.
        os.chmod(tmp.name, 0o644)
        os.replace(tmp.name, path)
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)  # unique names would pile up
        raise


def unique_path(name: str) -> Path:
    """Where a new note called `name` can go without replacing another.

    Only the final component of `name` is used, so a crafted upload filename
    can't land outside UPLOADS_DIR. Write to the result before the next
    `await`, or another request could be handed the same path.
    """
    path = UPLOADS_DIR / Path(name).name
    if not path.exists():
        return path

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    candidate = path.with_name(f"{path.stem}-{timestamp}{path.suffix}")
    attempt = 2
    while candidate.exists():  # same name twice within a second
        candidate = path.with_name(f"{path.stem}-{timestamp}-{attempt}{path.suffix}")
        attempt += 1
    return candidate


def slugify(title: str | None) -> str:
    slug = re.sub(r"[\W_]+", "-", (title or "").lower()).strip("-")
    return slug[:MAX_SLUG_LENGTH].rstrip("-") or "untitled"


def find_note(filename: str) -> tuple[dict, Path]:
    """The index row and file path for `filename`, or a 404.

    Routes come through here before touching the disk: only a name already in the
    index reaches the filesystem, which is what blocks path traversal.
    """
    note = db.get(filename)
    if note is None:
        raise HTTPException(status_code=404, detail="Note not found")

    path = UPLOADS_DIR / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Note file missing on disk")
    return note, path


def read_for_rewrite(path: Path) -> str:
    """A note's text, for callers that will write it back. Decoding loosely here
    would permanently replace any bytes that aren't UTF-8."""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=400,
            detail="This note isn't valid UTF-8, so the app won't rewrite it",
        )


def encode_text(text: str) -> bytes:
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        raise HTTPException(
            status_code=400, detail="Note contains characters that can't be saved"
        )


def content_hash(data: bytes) -> str:
    """Identifies one version of a note file, however it came to change."""
    return hashlib.sha256(data).hexdigest()


def create_note(name: str, text: str, data: bytes) -> dict:
    """Store a new note: the file first, then the index."""
    path = unique_path(name)
    write_file_atomic(path, data)
    db.upsert(path.name, text)
    return db.get(path.name)


def check_password(password: str) -> None:
    if not DELETE_PASSWORD or password != DELETE_PASSWORD:
        raise HTTPException(status_code=401, detail="Invalid password")


# --- routes ------------------------------------------------------------------


@app.post("/notes")
async def upload_note(file: UploadFile = File(...)):
    name = Path(file.filename or "").name
    if Path(name).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Only .md and .html files are allowed")

    contents = await file.read()

    # Frontmatter lives in the stored file, which stays the source of truth; the
    # block is stripped again when the note is served.
    try:
        text = contents.decode("utf-8")
        decoded = True
    except UnicodeDecodeError:
        # Still good enough to index; never written back.
        text = contents.decode("utf-8", errors="replace")
        decoded = False

    if decoded and is_markdown(name):
        # Blocking gateway call — keep it off the event loop.
        tagged = await run_in_threadpool(autotag, text, db.known_tags())
        if tagged is not None:
            text = tagged
            contents = text.encode("utf-8")

    return create_note(name, text, contents)


@app.post("/notes/compose")
async def compose_note(body: ComposeBody):
    """Create a markdown note from text typed into the app."""
    text = body.content
    if not text.strip():
        raise HTTPException(status_code=400, detail="Write something before saving")
    encode_text(text)

    _, markdown = frontmatter.split_frontmatter(text)
    name = f"{slugify(titles.from_markdown(markdown))}.md"

    tagged = await run_in_threadpool(autotag, text, db.known_tags())
    if tagged is not None:
        text = tagged

    # After tagging: adding frontmatter first would make the note look tagged.
    collection = (body.collection or "").strip()
    if collection:
        text = frontmatter.set_fields(text, {"collection": collection})

    return create_note(name, text, encode_text(text))


@app.get("/notes")
async def list_notes(
    tag: str | None = None,
    collection: str | None = None,
    q: str | None = None,
    sort: Literal["updated", "created", "title"] = "updated",
    archived: ArchivedFilter = "exclude",
):
    return db.list_notes(
        tag=tag, collection=collection, q=q, sort=sort, archived=archived
    )


@app.get("/tags")
async def list_tags(archived: ArchivedFilter = "exclude"):
    """Every tag in use, with how many notes carry it."""
    return db.list_tags(archived=archived)


@app.get("/collections")
async def list_collections(archived: ArchivedFilter = "exclude"):
    return db.list_collections(archived)


@app.get("/notes/{filename}")
async def get_note(filename: str):
    note, path = find_note(filename)
    content = path.read_text(encoding="utf-8", errors="replace")
    if is_markdown(filename):
        _, content = frontmatter.split_frontmatter(content)
    return {**note, "content": content}


@app.get("/notes/{filename}/raw")
async def get_raw_note(filename: str):
    """The whole file, frontmatter included. This is what the editor loads."""
    _, path = find_note(filename)
    return {
        "filename": filename,
        "hash": content_hash(path.read_bytes()),
        "content": read_for_rewrite(path),
    }


@app.put("/notes/{filename}")
async def edit_note(filename: str, body: EditBody):
    """Replace a markdown note's file. Never auto-tags: the author is in charge
    of the frontmatter once the note exists.

    Refused with a 409 if the file changed since the editor loaded it: an edit, a
    retag, a pin or a move between collections. Nothing is awaited between that
    check and the write, so with one process no other request can slip in between.

    The reply carries the new `hash`, for the editor's next save.
    """
    _, path = find_note(filename)
    if not is_markdown(filename):
        raise HTTPException(status_code=400, detail="Only .md notes can be edited")
    if body.base_hash != content_hash(path.read_bytes()):
        raise HTTPException(
            status_code=409, detail="This note changed since you opened it"
        )

    data = encode_text(body.content)
    write_file_atomic(path, data)
    db.upsert(filename, body.content)
    return {**db.get(filename), "hash": content_hash(data)}


@app.patch("/notes/{filename}")
async def patch_note(filename: str, body: PatchBody):
    """File, pin or archive a note. These organize it rather than edit it, so
    `updated_at` doesn't move and a note that is unpinned or unarchived returns to
    where it was.

    Archiving also unpins, and a note can't be pinned while it is archived.
    """
    note, path = find_note(filename)
    updates = {key: getattr(body, key) for key in body.model_fields_set}
    if "collection" in updates:
        updates["collection"] = (updates["collection"] or "").strip() or None
    if updates.get("pinned") and updates.get("archived", note["archived"]):
        raise HTTPException(
            status_code=400, detail="Unarchive the note before pinning it"
        )
    if updates.get("archived"):
        updates["pinned"] = False

    if updates and is_markdown(filename):
        original = read_for_rewrite(path)
        text = frontmatter.set_fields(original, updates)
        if text != original:
            write_file_atomic(path, encode_text(text))
        db.upsert(filename, text, touch=False)
    elif updates:
        # HTML has no frontmatter: the index is the only place to keep these.
        text = path.read_bytes().decode("utf-8", errors="replace")
        db.upsert(filename, text, touch=False, html_overrides=updates)

    return db.get(filename)


@app.post("/notes/{filename}/retag")
async def retag_note(filename: str, password: str = Query(...)):
    """Re-run the tagger on a stored note and rewrite its frontmatter.

    Unlike upload, a gateway failure is an error here: the caller asked for tags
    and should be told they didn't happen. The note is left untouched.
    """
    check_password(password)

    if not is_markdown(filename):
        raise HTTPException(status_code=400, detail="Only .md notes can be tagged")

    _, path = find_note(filename)
    _, body = frontmatter.split_frontmatter(read_for_rewrite(path))

    vocabulary = db.known_tags(excluding=filename)
    suggestion = await run_in_threadpool(tagger.suggest, body, vocabulary)
    if suggestion is None or not suggestion["tags"]:
        raise HTTPException(status_code=502, detail="Tagging service unavailable")

    # Read again: the note may have been edited or deleted during the gateway
    # call, and writing back the earlier text would undo that.
    _, path = find_note(filename)
    fields, body = frontmatter.split_frontmatter(read_for_rewrite(path))

    # Keep any fields the note already declares; only tags are replaced, and the
    # title is filled in only if the note has neither one nor a heading (see
    # autotag).
    fields["tags"] = suggestion["tags"]
    has_title = fields.get("title") or titles.from_markdown(body)
    if not has_title and suggestion["title"]:
        fields["title"] = suggestion["title"]
    text = frontmatter.dump(fields, body)

    write_file_atomic(path, encode_text(text))
    db.upsert(filename, text)
    return db.get(filename)


@app.delete("/notes/{filename}")
async def delete_note(filename: str, password: str = Query(...)):
    check_password(password)

    if db.get(filename) is None:
        raise HTTPException(status_code=404, detail="Note not found")

    (UPLOADS_DIR / filename).unlink(missing_ok=True)
    db.delete(filename)

    return {"deleted": filename}


# Serves the built frontend (frontend/dist copied here at Docker build time).
# Mounted last so it never shadows the /notes API routes above.
if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
