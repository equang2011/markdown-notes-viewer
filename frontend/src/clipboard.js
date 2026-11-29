// Copying text to the clipboard, including over plain HTTP (a phone pointed at a
// LAN address), where the Clipboard API doesn't exist.

// Returns a Promise<boolean>. Call it synchronously from a click handler: mobile
// Safari refuses a write that starts after anything has been awaited.
export function copyText(text) {
  if (navigator.clipboard?.writeText && window.isSecureContext) {
    return navigator.clipboard.writeText(text).then(
      () => true,
      () => fallback(text)
    );
  }
  return Promise.resolve(fallback(text));
}

// The older way: select the text in a hidden field and ask the browser to copy
// the selection.
function fallback(text) {
  const previousFocus = document.activeElement;
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  Object.assign(area.style, {
    position: "fixed",
    top: "0",
    left: "0",
    opacity: "0",
    fontSize: "16px", // anything smaller makes iOS zoom in on focus
  });
  document.body.appendChild(area);
  try {
    area.focus();
    area.select();
    area.setSelectionRange(0, text.length); // select() isn't enough on iOS
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    area.remove();
    previousFocus?.focus?.({ preventScroll: true });
  }
}
