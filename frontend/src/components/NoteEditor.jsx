import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import {
  composeNote,
  fetchRawNote,
  saveNote,
  ConflictError,
  LockedError,
} from "../api";

// A leading `---` block, closed by `---` at the start of a line. Only used to
// keep the preview tidy; the server does the real parsing.
const FRONTMATTER = /^---[ \t]*\n(?:[\s\S]*?\n)?---[ \t]*(?:\n|$)/;

/**
 * Writes a new note (no `filename`) or edits an existing one. The text is the
 * raw file, frontmatter included, because the file is the source of truth.
 */
export default function NoteEditor({
  filename,
  defaultCollection,
  collections,
  unlocked,
  onUnsavedChange,
  onCreated,
  onChanged,
  onClose,
  onLocked,
}) {
  const isNew = !filename;
  const [text, setText] = useState("");
  const [savedText, setSavedText] = useState(""); // what the file holds
  const [loaded, setLoaded] = useState(isNew);
  const [collection, setCollection] = useState(defaultCollection ?? "");
  const [saving, setSaving] = useState(false);
  const [justSaved, setJustSaved] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(""); // why a save was refused
  const [reloading, setReloading] = useState(false);
  const [tab, setTab] = useState("write"); // narrow screens show one pane
  const inFlight = useRef(false);
  // The `updated_at` of the version being edited, sent with every save.
  const baseUpdatedAt = useRef(null);
  const dirty = loaded && text !== savedText;

  function fail(e) {
    if (e instanceof LockedError) onLocked();
    else setError(e.message);
  }

  // Replaces the text with what the server holds.
  function show({ content, updated_at }) {
    // A textarea reports \n line endings; match it so an untouched note
    // doesn't look edited.
    const normalized = content.replace(/\r\n?/g, "\n");
    baseUpdatedAt.current = updated_at;
    setText(normalized);
    setSavedText(normalized);
    setLoaded(true);
    setError("");
    setConflict("");
  }

  useEffect(() => {
    if (loaded || !filename || !unlocked) return;
    let stale = false;
    fetchRawNote(filename)
      .then((note) => !stale && show(note))
      .catch((e) => !stale && fail(e));
    return () => {
      stale = true;
    };
  }, [filename, loaded, unlocked]);

  async function save() {
    // The ref blocks a second Ctrl+S from creating a second new note.
    if (inFlight.current || !loaded || !unlocked) return;
    if (isNew ? !text.trim() : !dirty) {
      if (isNew) setError("Write something before saving");
      return;
    }

    inFlight.current = true;
    setSaving(true);
    setError("");
    setConflict("");
    const sent = text;
    try {
      if (isNew) {
        const note = await composeNote(sent, collection.trim());
        // The server may have added frontmatter: reload what it wrote.
        setLoaded(false);
        onCreated(note.filename);
      } else {
        const note = await saveNote(filename, sent, baseUpdatedAt.current);
        baseUpdatedAt.current = note.updated_at;
        setSavedText(sent);
      }
      setJustSaved(true);
      onChanged();
    } catch (e) {
      if (e instanceof ConflictError) setConflict(e.message);
      else fail(e);
    } finally {
      inFlight.current = false;
      setSaving(false);
    }
  }

  async function reload() {
    if (inFlight.current) return;
    const question =
      "Replace your text with the saved version? Copy anything you want to keep first.";
    if (dirty && !window.confirm(question)) return;

    inFlight.current = true;
    setReloading(true);
    try {
      show(await fetchRawNote(filename));
      setJustSaved(false);
    } catch (e) {
      fail(e); // the text stays as it was
    } finally {
      inFlight.current = false;
      setReloading(false);
    }
  }

  const latestSave = useRef(save);
  latestSave.current = save;

  useEffect(() => {
    function onKeyDown(e) {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "s") {
        e.preventDefault();
        latestSave.current();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    onUnsavedChange(dirty);
    if (!dirty) return;
    function warn(e) {
      e.preventDefault();
      e.returnValue = "";
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty, onUnsavedChange]);

  useEffect(() => () => onUnsavedChange(false), [onUnsavedChange]);

  let status = "";
  if (saving) status = "Saving…";
  else if (dirty) status = "Unsaved changes";
  else if (justSaved) status = "Saved";

  return (
    <div className="editor">
      <div className="editor-toolbar">
        <button className="back-button" onClick={onClose}>
          {isNew ? "Cancel" : "← Back"}
        </button>
        <span className="editor-status" role="status">
          {status}
        </span>
        <button
          className="primary-button"
          onClick={save}
          disabled={saving || reloading || !loaded || (!isNew && !dirty)}
        >
          Save
        </button>
      </div>
      {conflict && (
        <p className="error conflict" role="alert">
          {conflict}
          <button
            className="primary-button"
            onClick={reload}
            disabled={reloading}
          >
            Reload
          </button>
        </p>
      )}
      {error && <p className="error">{error}</p>}

      {isNew && (
        <label className="collection-picker">
          Collection
          <input
            className="text-input"
            list="editor-collection-options"
            placeholder="Unfiled"
            value={collection}
            onChange={(e) => setCollection(e.target.value)}
          />
          <datalist id="editor-collection-options">
            {collections.map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
        </label>
      )}

      <div className="editor-tabs">
        {["write", "preview"].map((name) => (
          <button
            key={name}
            className={`tag ${tab === name ? "tag-active" : ""}`}
            aria-pressed={tab === name}
            onClick={() => setTab(name)}
          >
            {name === "write" ? "Write" : "Preview"}
          </button>
        ))}
      </div>

      <div className="editor-panes">
        <textarea
          className={`editor-pane editor-input ${tab === "write" ? "active" : ""}`}
          aria-label="Note text"
          placeholder={loaded ? "# Title\n\nStart writing…" : "Loading…"}
          value={text}
          readOnly={!loaded || reloading || (isNew && saving)}
          autoFocus={isNew}
          onChange={(e) => setText(e.target.value)}
        />
        <article
          className={`editor-pane markdown-body ${tab === "preview" ? "active" : ""}`}
          aria-label="Preview"
        >
          <ReactMarkdown>{text.replace(FRONTMATTER, "")}</ReactMarkdown>
        </article>
      </div>
    </div>
  );
}
