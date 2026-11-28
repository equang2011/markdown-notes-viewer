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

export function fetchNotes({ tag, collection, q, sort } = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries({ tag, collection, q, sort })) {
    if (value) params.set(key, value);
  }
  return request(`/notes?${params}`, undefined, "Failed to load notes");
}

export function fetchTags() {
  return request("/tags", undefined, "Failed to load tags");
}

export function fetchCollections() {
  return request("/collections", undefined, "Failed to load collections");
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

// `baseUpdatedAt` is the note's `updated_at` when its text was loaded or last
// saved. The server refuses the save if it has moved on.
export function saveNote(filename, content, baseUpdatedAt) {
  return request(
    notePath(filename),
    jsonBody("PUT", { content, base_updated_at: baseUpdatedAt }),
    "Save failed"
  );
}

// Only the keys given are changed; `collection: null` unfiles the note.
export function patchNote(filename, { collection, pinned }) {
  return request(
    notePath(filename),
    jsonBody("PATCH", { collection, pinned }),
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
