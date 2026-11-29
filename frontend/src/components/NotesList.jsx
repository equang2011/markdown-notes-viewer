import { useEffect, useRef, useState } from "react";
import DOMPurify from "dompurify";
import { retagNote, patchNote, LockedError } from "../api";
import { archiveToast } from "../archive";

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
  showToast,
  emptyMessage,
}) {
  const [busy, setBusy] = useState(null);
  const [errors, setErrors] = useState({});
  // Rows being archived or restored. They leave at once, and stay gone until a
  // list that reflects the change arrives.
  const [hidden, setHidden] = useState(() => new Set());
  const saved = useRef([]); // saved on the server, awaiting that list

  useEffect(() => {
    // A list arriving now was requested after these changes were saved.
    const done = saved.current.splice(0);
    if (done.length > 0) done.forEach(unhide);
  }, [notes]);

  function unhide(filename) {
    setHidden((prev) => {
      const next = new Set(prev);
      next.delete(filename);
      return next;
    });
  }

  // Resolves to whether the action worked.
  async function run(filename, action) {
    setErrors((prev) => ({ ...prev, [filename]: "" }));
    try {
      await action();
      onChanged();
      return true;
    } catch (e) {
      if (e instanceof LockedError) onLocked();
      else setErrors((prev) => ({ ...prev, [filename]: e.message }));
      return false;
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

  async function toggleArchived(note, byKeyboard) {
    const { filename } = note;
    setHidden((prev) => new Set(prev).add(filename));
    const worked = await run(filename, async () => {
      await patchNote(filename, { archived: !note.archived });
      saved.current.push(filename);
    });
    if (!worked) {
      unhide(filename);
      return;
    }
    showToast({
      ...archiveToast(note, { showToast, onChanged, onLocked }),
      takeFocus: byKeyboard,
    });
  }

  const shown = notes.filter((note) => !hidden.has(note.filename));
  if (shown.length === 0) {
    return <p className="empty">{emptyMessage}</p>;
  }

  return (
    <ul className="notes-list">
      {shown.map((note) => {
        const name = note.title || note.filename;
        const archiveLabel = note.archived ? "Unarchive" : "Archive";
        return (
          <li key={note.filename} className="note-row">
            {/* What the buttons are positioned against; an error goes below. */}
            <div className="note-card">
              {!note.archived && (
                <button
                  className={`pin-button ${note.pinned ? "pinned" : ""}`}
                  aria-pressed={note.pinned}
                  aria-label={note.pinned ? "Unpin note" : "Pin note"}
                  title={note.pinned ? "Unpin" : "Pin"}
                  onClick={() => togglePin(note)}
                >
                  {note.pinned ? "★" : "☆"}
                </button>
              )}
              <button
                className={`note-item ${note.archived ? "no-pin" : ""}`}
                onClick={() => onSelect(note.filename)}
              >
                <span className="note-filename">{name}</span>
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
              <div className="row-actions">
                <button
                  className="archive-button"
                  aria-label={`${archiveLabel} “${name}”`}
                  title={
                    note.archived
                      ? "Move back to your notes"
                      : "Move to Archived"
                  }
                  // A click made with the keyboard has no click count.
                  onClick={(e) => toggleArchived(note, e.detail === 0)}
                >
                  {archiveLabel}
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
              </div>
            </div>
            {errors[note.filename] && (
              <p className="error">{errors[note.filename]}</p>
            )}
          </li>
        );
      })}
    </ul>
  );
}
