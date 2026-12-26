/** The knowledge tree changed somewhere: a sheet renamed, moved, added or deleted a node. Pages that show the
 * tree read it again when they hear this. */
const CHANGED = "hub-kb-changed";

export function kbChanged(): void {
  window.dispatchEvent(new Event(CHANGED));
}

export function onKbChanged(handler: () => void): () => void {
  window.addEventListener(CHANGED, handler);
  return () => window.removeEventListener(CHANGED, handler);
}
