import { useEffect, useRef, useState } from "react";

const TOAST_MS = 5000;

function ToastBox({ message, actionLabel, onAction, takeFocus, onDismiss }) {
  const box = useRef(null);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);

  // For keyboard users: the button they pressed has gone, and focus with it.
  // Landing on the toast puts its action one Tab away.
  useEffect(() => {
    if (takeFocus && document.activeElement === document.body) {
      box.current.focus();
    }
  }, [takeFocus]);

  // Stays while the pointer or the keyboard is on it, then gets the full time
  // again.
  useEffect(() => {
    if (hovered || focused) return;
    const timer = setTimeout(onDismiss, TOAST_MS);
    return () => clearTimeout(timer);
  }, [hovered, focused, onDismiss]);

  return (
    <div
      ref={box}
      className="toast"
      tabIndex={takeFocus ? -1 : undefined}
      // Touch screens have no "pointer leaves", so only a mouse counts.
      onPointerEnter={(e) => e.pointerType === "mouse" && setHovered(true)}
      onPointerLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setFocused(false);
      }}
    >
      <span className="toast-message">{message}</span>
      {actionLabel && (
        <>
          <span aria-hidden="true">·</span>
          <button
            className="toast-action"
            onClick={() => {
              onDismiss(); // first, so the action can show a toast of its own
              onAction();
            }}
          >
            {actionLabel}
          </button>
        </>
      )}
    </div>
  );
}

/**
 * A short message at the bottom of the screen, with at most one action. `toast`
 * is null or { id, message, actionLabel, onAction, takeFocus }; a new `id`
 * starts the clock again.
 */
export default function Toast({ toast, onDismiss }) {
  // The region stays while empty: screen readers only reliably announce changes
  // to one that is already on the page.
  return (
    <div className="toast-region" role="status">
      {toast && <ToastBox key={toast.id} {...toast} onDismiss={onDismiss} />}
    </div>
  );
}
