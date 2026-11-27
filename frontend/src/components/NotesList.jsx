import { useState } from "react";
import DOMPurify from "dompurify";
import { retagNote, patchNote, LockedError } from "../api";

function formatWhen(iso) {
  const date = new Date(iso);
  const minutes = Math.floor((Date.now() - date) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days <= 7) return `${days}d ago`;
  return date.toLocaleDateString();
}

export default function NotesList({
  notes,
  onSelect,
  onChanged,
  onLocked,
  emptyMessage,
}) {
  const [busy, setBusy] = useState(null);
  const [errors, setErrors] = useState({});

  async function run(filename, action) {
    setErrors((prev) => ({ ...prev, [filename]: "" }));
    try {
      await action();
      onChanged();
    } catch (e) {
      if (e instanceof LockedError) onLocked();
      else setErrors((prev) => ({ ...prev, [filename]: e.message }));
    }
  }

  async function handleRetag(filename) {
    const password = prompt("Password to retag this note:");
    if (!password) return;

    setBusy(filename);
    await run(filename, () => retagNote(filename, password));
    setBusy(null);
  }

  function togglePin(note) {
    run(note.filename, () =>
      patchNote(note.filename, { pinned: !note.pinned })
    );
  }

  if (notes.length === 0) {
    return <p className="empty">{emptyMessage}</p>;
  }

  return (
    <ul className="notes-list">
      {notes.map((note) => (
        <li key={note.filename} className="note-row">
          <button
            className={`pin-button ${note.pinned ? "pinned" : ""}`}
            aria-pressed={note.pinned}
            aria-label={note.pinned ? "Unpin note" : "Pin note"}
            title={note.pinned ? "Unpin" : "Pin"}
            onClick={() => togglePin(note)}
          >
            {note.pinned ? "★" : "☆"}
          </button>
          <button className="note-item" onClick={() => onSelect(note.filename)}>
            <span className="note-filename">{note.title || note.filename}</span>
            <span className="note-meta">
              {note.collection && `${note.collection} · `}
              {formatWhen(note.updated_at)}
            </span>
            {note.tags?.length > 0 && (
              <span className="note-tags">
                {note.tags.map((tag) => (
                  <span key={tag} className="tag tag-static">
                    {tag}
                  </span>
                ))}
              </span>
            )}
            {note.snippet && (
              <span
                className="snippet"
                dangerouslySetInnerHTML={{
                  __html: DOMPurify.sanitize(note.snippet, {
                    ALLOWED_TAGS: ["mark"],
                  }),
                }}
              />
            )}
          </button>
          {note.filename.toLowerCase().endsWith(".md") && (
            <button
              className="retag-button"
              disabled={busy !== null}
              onClick={() => handleRetag(note.filename)}
            >
              {busy === note.filename
                ? "Tagging…"
                : note.tags?.length > 0
                  ? "Retag"
                  : "Tag"}
            </button>
          )}
          {errors[note.filename] && (
            <p className="error">{errors[note.filename]}</p>
          )}
        </li>
      ))}
    </ul>
  );
}
