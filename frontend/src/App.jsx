import { useCallback, useEffect, useRef, useState } from "react";
import Sidebar from "./components/Sidebar.jsx";
import NotesList from "./components/NotesList.jsx";
import NoteDetail from "./components/NoteDetail.jsx";
import NoteEditor from "./components/NoteEditor.jsx";
import LockScreen from "./components/LockScreen.jsx";
import {
  fetchAuthStatus,
  fetchCollections,
  fetchNotes,
  fetchTags,
  LockedError,
} from "./api";

const SEARCH_DELAY_MS = 250;

const EMPTY_LIBRARY = {
  notes: null, // null until the first load
  tags: [],
  collections: { collections: [], unfiled: 0, total: 0 },
};

function useDebounced(value, delay) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

export default function App() {
  const [library, setLibrary] = useState(EMPTY_LIBRARY);
  const [filters, setFilters] = useState({
    q: "",
    tag: null,
    collection: null,
    sort: "updated",
  });
  // `session` goes up on every navigation, so each visit to the editor starts
  // fresh while the first save of a new note keeps the same editor.
  const [view, setView] = useState({ mode: "list", session: 0 });
  const [revision, setRevision] = useState(0); // goes up after any change
  const [error, setError] = useState("");
  // null until we know; { pinLength } when the site is locked.
  const [lock, setLock] = useState(null);
  const [unlocked, setUnlocked] = useState(false);
  const [hasUnlocked, setHasUnlocked] = useState(false);
  const unsaved = useRef(false);
  const q = useDebounced(filters.q, SEARCH_DELAY_MS);
  const { tag, collection, sort } = filters;

  const handleUnlocked = useCallback(() => {
    setUnlocked(true);
    setHasUnlocked(true);
    setRevision((r) => r + 1);
  }, []);

  // Session expired or cookie cleared: back to the lock screen.
  const handleLocked = useCallback(() => {
    document.activeElement?.blur();
    setUnlocked(false);
    fetchAuthStatus()
      .then((s) => setLock({ pinLength: s.pin_length }))
      .catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    fetchAuthStatus()
      .then((s) => {
        if (s.authed) handleUnlocked();
        else setLock({ pinLength: s.pin_length });
      })
      .catch((e) => setError(e.message));
  }, [handleUnlocked]);

  useEffect(() => {
    if (!unlocked) return;
    let stale = false; // a slower, older request must not overwrite a newer one
    Promise.all([
      fetchNotes({ q, tag, collection, sort }),
      fetchTags(),
      fetchCollections(),
    ])
      .then(([notes, tags, collections]) => {
        if (stale) return;
        setLibrary({ notes, tags, collections });
        setError("");
      })
      .catch((e) => {
        if (stale) return;
        if (e instanceof LockedError) handleLocked();
        else setError(e.message);
      });
    return () => {
      stale = true;
    };
  }, [unlocked, q, tag, collection, sort, revision, handleLocked]);

  const reload = useCallback(() => setRevision((r) => r + 1), []);
  const setUnsaved = useCallback((value) => {
    unsaved.current = value;
  }, []);

  // Every way of leaving the editor goes through here.
  function navigate(next) {
    if (unsaved.current && !window.confirm("Discard unsaved changes?")) {
      return false;
    }
    unsaved.current = false;
    setView((v) => ({ ...next, session: v.session + 1 }));
    return true;
  }

  function changeFilters(changes) {
    if (view.mode !== "list" && !navigate({ mode: "list" })) return;
    setFilters((f) => ({ ...f, ...changes }));
  }

  function handleCreated(session, filename) {
    // Ignored if the user has moved on while the note was being saved.
    setView((v) =>
      v.session === session ? { ...v, mode: "edit", filename } : v
    );
  }

  if (!hasUnlocked) {
    if (lock) {
      return (
        <LockScreen pinLength={lock.pinLength} onUnlocked={handleUnlocked} />
      );
    }
    return <div className="app">{error && <p className="error">{error}</p>}</div>;
  }

  const collectionNames = library.collections.collections.map(
    (c) => c.collection
  );
  const filtering = q.trim() || tag || collection;

  return (
    <>
      {!unlocked && lock && (
        <LockScreen pinLength={lock.pinLength} onUnlocked={handleUnlocked} />
      )}
      {/* Hidden rather than removed while locked, so unsaved text survives. */}
      <div className="app" hidden={!unlocked}>
        <h1>Markdown Notes</h1>
        <div className="layout">
          <Sidebar
            filters={filters}
            tags={library.tags}
            collections={library.collections}
            onFilter={changeFilters}
            onNew={() => navigate({ mode: "new" })}
            onUploaded={reload}
            onLocked={handleLocked}
          />
          <main className="main">
            {error && <p className="error">{error}</p>}

            {view.mode === "list" && (
              <>
                <div className="list-toolbar">
                  {q.trim() ? (
                    <span>Sorted by relevance</span>
                  ) : (
                    <label>
                      Sort:{" "}
                      <select
                        value={sort}
                        onChange={(e) => changeFilters({ sort: e.target.value })}
                      >
                        <option value="updated">Updated</option>
                        <option value="created">Created</option>
                        <option value="title">Title</option>
                      </select>
                    </label>
                  )}
                </div>
                {library.notes === null ? (
                  !error && <p className="empty">Loading…</p>
                ) : (
                  <NotesList
                    notes={library.notes}
                    onSelect={(filename) =>
                      navigate({ mode: "note", filename })
                    }
                    onChanged={reload}
                    onLocked={handleLocked}
                    emptyMessage={
                      filtering
                        ? "No notes match."
                        : "No notes yet. Write one or upload a file."
                    }
                  />
                )}
              </>
            )}

            {view.mode === "note" && (
              <NoteDetail
                key={view.filename}
                filename={view.filename}
                revision={revision}
                collections={collectionNames}
                onBack={() => navigate({ mode: "list" })}
                onEdit={() =>
                  navigate({ mode: "edit", filename: view.filename })
                }
                onSelectTag={(selected) => changeFilters({ tag: selected })}
                onChanged={reload}
                onLocked={handleLocked}
              />
            )}

            {(view.mode === "new" || view.mode === "edit") && (
              <NoteEditor
                key={view.session}
                filename={view.filename}
                defaultCollection={
                  collection === "__unfiled__" ? null : collection
                }
                collections={collectionNames}
                unlocked={unlocked}
                onUnsavedChange={setUnsaved}
                onCreated={(filename) => handleCreated(view.session, filename)}
                onChanged={reload}
                onClose={() =>
                  navigate(
                    view.filename
                      ? { mode: "note", filename: view.filename }
                      : { mode: "list" }
                  )
                }
                onLocked={handleLocked}
              />
            )}
          </main>
        </div>
      </div>
    </>
  );
}
