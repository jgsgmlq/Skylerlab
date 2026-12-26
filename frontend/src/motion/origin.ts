import { useEffect } from "react";

/**
 * Where a reading sheet grows out of. Anything that can open one remembers itself when it is pressed; a sheet
 * that opens a moment later takes that element and starts from its rectangle (ReadingLayer).
 */
let pressed: { el: HTMLElement; at: number } | null = null;

const OPENERS = "a, button, [role='button'], [role='tab'], [role='option'], .item, .q-card, .run-row, .lead, .mini-row, .tree-node";

function remember(target: EventTarget | null) {
  const el = (target as Element | null)?.closest?.(OPENERS);
  if (el instanceof HTMLElement) pressed = { el, at: performance.now() };
}

/** Remembers what was pressed anywhere on the page, by pointer or from the keyboard. Call it once, in App. */
export function useOrigin() {
  useEffect(() => {
    const onPointer = (event: PointerEvent) => remember(event.target);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Enter" || event.key === " ") remember(document.activeElement);
    };
    window.addEventListener("pointerdown", onPointer, { capture: true, passive: true });
    window.addEventListener("keydown", onKey, { capture: true });
    return () => {
      window.removeEventListener("pointerdown", onPointer, { capture: true });
      window.removeEventListener("keydown", onKey, { capture: true });
    };
  }, []);
}

/** The element to grow out of: what was pressed a moment ago, if it is still on the page. Reading it forgets it. */
export function takeOrigin(maxAge = 1500): HTMLElement | null {
  const hit = pressed;
  pressed = null;
  if (!hit || performance.now() - hit.at > maxAge) return null;
  return hit.el.isConnected ? hit.el : null;
}
