// In dev, hits the local backend directly. In production (Docker build),
// VITE_API_BASE is set to "" so requests are relative (same-origin as the
// backend, which serves both the API and the built frontend).
const API_BASE = import.meta.env.VITE_API_BASE ?? "http://localhost:8000";

// Thrown when the site lock rejects a request, so the app can show the lock
// screen instead of an error message.
export class LockedError extends Error {}

// Thrown when a save is refused because the note changed after it was loaded.
export class ConflictError extends Error {}

async function request(path, options, failureMessage) {
  const res = await fetch(`${API_BASE}${path}`, options);
  if (res.ok) return res.json();

  const { detail } = await res.json().catch(() => ({}));
  // A wrong delete/retag password is a 401 too; only the site lock says this.
  if (res.status === 401 && detail === "Locked") throw new LockedError(detail);
  const message = typeof detail === "string" ? detail : failureMessage;
  if (res.status === 409) throw new ConflictError(message);
  throw new Error(message);
}

function jsonBody(method, body) {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

function notePath(filename) {
  return `/notes/${encodeURIComponent(filename)}`;
}

export function fetchAuthStatus() {
  return request("/auth/status", undefined, "Failed to reach server");
}

export function login(pin) {
  return request("/auth/login", jsonBody("POST", { pin }), "Login failed");
}

// Leaves out anything unset, so the server's default applies.
function withQuery(path, values) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value) params.set(key, value);
  }
  return `${path}?${params}`;
}

// In these three, `archived` says which notes to cover: "exclude" (the server's
// default), "only" or "include".
export function fetchNotes({ tag, collection, q, sort, archived } = {}) {
  return request(
    withQuery("/notes", { tag, collection, q, sort, archived }),
    undefined,
    "Failed to load notes"
  );
}

export function fetchTags({ archived } = {}) {
  return request(
    withQuery("/tags", { archived }),
    undefined,
    "Failed to load tags"
  );
}

export function fetchCollections({ archived } = {}) {
  return request(
    withQuery("/collections", { archived }),
    undefined,
    "Failed to load collections"
  );
}

export function fetchNote(filename) {
  return request(notePath(filename), undefined, "Failed to load note");
}

export function fetchRawNote(filename) {
  return request(`${notePath(filename)}/raw`, undefined, "Failed to load note");
}

export function uploadNote(file) {
  const formData = new FormData();
  formData.append("file", file);
  return request("/notes", { method: "POST", body: formData }, "Upload failed");
}

export function composeNote(content, collection) {
  return request(
    "/notes/compose",
    jsonBody("POST", { content, collection: collection || null }),
    "Save failed"
  );
}

// `baseHash` is the `hash` that came with the text when it was loaded or last
// saved. The server refuses the save if the file has changed since.
export function saveNote(filename, content, baseHash) {
  return request(
    notePath(filename),
    jsonBody("PUT", { content, base_hash: baseHash }),
    "Save failed"
  );
}

// Only the keys given are changed; `collection: null` unfiles the note.
export function patchNote(filename, { collection, pinned, archived }) {
  return request(
    notePath(filename),
    jsonBody("PATCH", { collection, pinned, archived }),
    "Update failed"
  );
}

export function retagNote(filename, password) {
  return request(
    `${notePath(filename)}/retag?password=${encodeURIComponent(password)}`,
    { method: "POST" },
    "Retag failed"
  );
}

export function deleteNote(filename, password) {
  return request(
    `${notePath(filename)}?password=${encodeURIComponent(password)}`,
    { method: "DELETE" },
    "Delete failed"
  );
}
