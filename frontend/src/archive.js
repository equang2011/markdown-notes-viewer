// What the list and the note page share when a note is archived or restored.
import { patchNote, LockedError } from "./api";

/**
 * The toast to show afterwards, with its Undo. `before` is the note as it was.
 *
 * Undo can be pressed after the screen that offered it has gone, so everything it
 * calls has to belong to the app.
 */
export function archiveToast(before, { showToast, onChanged, onLocked }) {
  const { filename } = before;
  const restored = before.archived;
  // Undoing an archive also brings back the pin that archiving removed.
  const undo = restored
    ? { archived: true }
    : { archived: false, pinned: before.pinned };

  return {
    message: `${restored ? "Restored" : "Archived"} “${before.title || filename}”`,
    actionLabel: "Undo",
    onAction: async () => {
      try {
        await patchNote(filename, undo);
        onChanged();
      } catch (e) {
        if (e instanceof LockedError) onLocked();
        else showToast({ message: `Couldn't undo: ${e.message}` });
      }
    },
  };
}
