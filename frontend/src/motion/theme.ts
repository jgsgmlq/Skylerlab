import { flushSync } from "react-dom";
import { prefersReducedMotion } from "../lib/gsap";

type WithViewTransition = Document & {
  startViewTransition?: (update: () => void) => { finished: Promise<void> };
};

/**
 * Changes the theme as a circle of the new one that opens from where the switch was pressed (the View
 * Transitions API). A browser without it, or a system that asks for less motion, changes at once.
 */
export function switchTheme(update: () => void, origin?: { x: number; y: number }): void {
  const root = document.documentElement;
  const start = (document as WithViewTransition).startViewTransition?.bind(document);
  if (!start || prefersReducedMotion()) {
    update();
    return;
  }
  root.style.setProperty("--vt-x", `${origin?.x ?? window.innerWidth}px`);
  root.style.setProperty("--vt-y", `${origin?.y ?? window.innerHeight}px`);
  const changing = start(() => flushSync(update));
  changing.finished.finally(() => {
    root.style.removeProperty("--vt-x");
    root.style.removeProperty("--vt-y");
  });
}
