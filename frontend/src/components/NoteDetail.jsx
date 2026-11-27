import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import DOMPurify from "dompurify";
import { fetchNote, deleteNote, patchNote, LockedError } from "../api";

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
}) {
  const [note, setNote] = useState(null);
  const [error, setError] = useState("");
  const [deleting, setDeleting] = useState(false);
  const saves = useRef(Promise.resolve());

  function fail(e) {
    if (e instanceof LockedError) onLocked();
    else setError(e.message);
  }

  useEffect(() => {
    let stale = false;
    fetchNote(filename)
      .then((loaded) => {
        if (stale) return;
        setNote(loaded);
        setError("");
      })
      .catch((e) => !stale && fail(e));
    return () => {
      stale = true;
    };
  }, [filename, revision]);

  // Queued, so changes apply in the order they were made.
  function patch(changes) {
    saves.current = saves.current.then(async () => {
      try {
        const updated = await patchNote(filename, changes);
        setNote((current) => current && { ...current, ...updated });
        setError("");
        onChanged();
      } catch (e) {
        fail(e);
      }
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
        {note && (
          <button
            className={`pin-toggle pin-button ${note.pinned ? "pinned" : ""}`}
            aria-pressed={note.pinned}
            onClick={() => patch({ pinned: !note.pinned })}
          >
            {note.pinned ? "★ Pinned" : "☆ Pin"}
          </button>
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
