import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import DOMPurify from "dompurify";
import {
  fetchNote,
  fetchRawNote,
  deleteNote,
  patchNote,
  LockedError,
} from "../api";
import { archiveToast } from "../archive";
import { copyText } from "../clipboard";

const COPIED_MS = 2000;

function isHtmlFilename(filename) {
  const name = filename.toLowerCase();
  return name.endsWith(".html") || name.endsWith(".htm");
}

function NoteHeader({ note, onSelectTag }) {
  const metaEntries = Object.entries(note.meta ?? {});
  const hasTags = note.tags?.length > 0;
  if (!hasTags && metaEntries.length === 0) return null;

  return (
    <div className="note-header">
      {hasTags && (
        <div className="note-tags">
          {note.tags.map((tag) => (
            <button
              key={tag}
              className="tag"
              onClick={() => onSelectTag?.(tag)}
            >
              {tag}
            </button>
          ))}
        </div>
      )}
      {metaEntries.length > 0 && (
        <dl className="note-fields">
          {metaEntries.map(([key, value]) => (
            <div key={key}>
              <dt>{key}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

// Both labels occupy the same spot, so the button keeps its width and its
// neighbours don't move when it changes.
function CopyButton({ label, copied, disabled, onClick }) {
  return (
    <>
      <button className="copy-button" onClick={onClick} disabled={disabled}>
        <span className={copied ? "unseen" : ""}>{label}</span>
        <span className={copied ? "" : "unseen"}>Copied ✓</span>
      </button>
      {/* Screen readers don't reliably announce changes inside a button. */}
      <span className="visually-hidden" role="status">
        {copied ? "Copied" : ""}
      </span>
    </>
  );
}

function CollectionPicker({ value, options, onSave }) {
  const [draft, setDraft] = useState(value);

  useEffect(() => setDraft(value), [value]);

  function save() {
    const next = draft.trim();
    setDraft(next);
    if (next !== value) onSave(next || null);
  }

  return (
    <label className="collection-picker">
      Collection
      <input
        className="text-input"
        list="collection-options"
        placeholder="Unfiled"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
        }}
      />
      <datalist id="collection-options">
        {options.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
    </label>
  );
}

export default function NoteDetail({
  filename,
  revision,
  collections,
  onBack,
  onEdit,
  onSelectTag,
  onChanged,
  onLocked,
  showToast,
}) {
  const [note, setNote] = useState(null);
  const [error, setError] = useState("");
  const [deleting, setDeleting] = useState(false);
  // The whole file of a markdown note, fetched ahead of any tap on Copy.
  // undefined while the first request is out, null if it failed.
  const [rawText, setRawText] = useState(undefined);
  // When the last copy succeeded, while the button still says so.
  const [copiedAt, setCopiedAt] = useState(null);
  const saves = useRef(Promise.resolve());
  // The note as the server last described it. Queued changes read this, as
  // `note` may not have caught up with the change before.
  const latest = useRef(null);
  const htmlBody = useRef(null);
  const isHtml = isHtmlFilename(filename);

  function fail(e) {
    if (e instanceof LockedError) onLocked();
    else setError(e.message);
  }

  useEffect(() => {
    let stale = false;
    fetchNote(filename)
      .then((loaded) => {
        if (stale) return;
        latest.current = loaded;
        setNote(loaded);
        setError("");
      })
      .catch((e) => !stale && fail(e));
    if (!isHtml) {
      // No error shown on failure (a note that isn't UTF-8, say): Copy falls
      // back to the text on the page.
      fetchRawNote(filename)
        .then(({ content }) => !stale && setRawText(content))
        .catch(() => !stale && setRawText(null));
    }
    return () => {
      stale = true;
    };
  }, [filename, revision]);

  useEffect(() => {
    if (copiedAt === null) return;
    const timer = setTimeout(() => setCopiedAt(null), COPIED_MS);
    return () => clearTimeout(timer);
  }, [copiedAt]);

  // Nothing may be awaited before copyText: mobile Safari only allows a clipboard
  // write started directly by the tap. So the text must already be in memory.
  function handleCopy() {
    // A markdown note is copied as stored, frontmatter included. An HTML note is
    // copied as the words on screen, never its source.
    const text = isHtml ? htmlBody.current.innerText : rawText ?? note.content;
    copyText(text.replace(/\r\n?/g, "\n")).then((copied) => {
      setCopiedAt(copied ? Date.now() : null);
      setError(
        copied ? "" : "Couldn't copy. Select the text and copy it manually."
      );
    });
  }

  // Queued, so changes apply in the order they were made. `onSaved` is given the
  // note as it was just before this change.
  function patch(changes, onSaved) {
    saves.current = saves.current.then(async () => {
      const before = latest.current;
      try {
        const updated = await patchNote(filename, changes);
        latest.current = { ...latest.current, ...updated };
        setNote((current) => current && { ...current, ...updated });
        setError("");
        onChanged();
        onSaved?.(before);
      } catch (e) {
        fail(e);
      }
    });
  }

  function setArchived(archived, byKeyboard) {
    patch({ archived }, (before) => {
      // Pressed twice before the first reply: the first toast stands.
      if (before.archived === archived) return;
      showToast({
        ...archiveToast(before, { showToast, onChanged, onLocked }),
        takeFocus: byKeyboard,
      });
    });
  }

  // Leaving the collection field saves it; let that land before the editor
  // loads the file.
  async function handleEdit() {
    await saves.current;
    onEdit();
  }

  const handleDelete = async () => {
    const password = prompt("Password to delete this note:");
    if (!password) return;

    setDeleting(true);
    try {
      await deleteNote(filename, password);
      onChanged();
      onBack();
    } catch (e) {
      fail(e);
      setDeleting(false);
    }
  };

  return (
    <div>
      <div className="note-detail-header">
        <button className="back-button" onClick={onBack}>
          ← Back
        </button>
        {note && !isHtmlFilename(note.filename) && (
          <button className="primary-button" onClick={handleEdit}>
            Edit
          </button>
        )}
        <CopyButton
          label={isHtml ? "Copy text" : "Copy as Markdown"}
          copied={copiedAt !== null}
          // Also waits for the raw file, or a quick tap would miss frontmatter.
          disabled={!note || (!isHtml && rawText === undefined)}
          onClick={handleCopy}
        />
        {note && !note.archived && (
          <>
            <button
              className={`pin-toggle pin-button ${note.pinned ? "pinned" : ""}`}
              aria-pressed={note.pinned}
              onClick={() => patch({ pinned: !note.pinned })}
            >
              {note.pinned ? "★ Pinned" : "☆ Pin"}
            </button>
            <button
              className="archive-button"
              onClick={(e) => setArchived(true, e.detail === 0)}
            >
              Archive
            </button>
          </>
        )}
        <button
          className="delete-button"
          onClick={handleDelete}
          disabled={deleting}
        >
          {deleting ? "Deleting..." : "Delete"}
        </button>
      </div>
      {error && <p className="error">{error}</p>}
      {!note && !error && <p>Loading...</p>}
      {note?.archived && (
        <div className="archived-banner">
          <span>This note is archived.</span>
          <button
            className="archive-button"
            onClick={(e) => setArchived(false, e.detail === 0)}
          >
            Unarchive
          </button>
        </div>
      )}
      {note && (
        <CollectionPicker
          value={note.collection ?? ""}
          options={collections}
          onSave={(collection) => patch({ collection })}
        />
      )}
      {note && <NoteHeader note={note} onSelectTag={onSelectTag} />}
      {note && isHtmlFilename(note.filename) && (
        <article
          ref={htmlBody}
          className="markdown-body"
          dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(note.content) }}
        />
      )}
      {note && !isHtmlFilename(note.filename) && (
        <article className="markdown-body">
          <ReactMarkdown>{note.content}</ReactMarkdown>
        </article>
      )}
    </div>
  );
}
