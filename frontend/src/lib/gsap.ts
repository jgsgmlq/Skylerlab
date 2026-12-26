import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";

gsap.registerPlugin(ScrollTrigger);

export { gsap, ScrollTrigger };

/** Motion that is purely decorative is skipped when the system asks for less of it. */
export function prefersReducedMotion(): boolean {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

export function finePointer(): boolean {
  return window.matchMedia?.("(pointer: fine)").matches ?? false;
}

/** Layout position of an element in the document, unaffected by transforms. */
export function documentTop(element: HTMLElement): number {
  let top = 0;
  let node: Element | null = element;
  while (node instanceof HTMLElement) {
    top += node.offsetTop;
    node = node.offsetParent;
  }
  return top;
}

/**
 * Scroll positions where a reveal begins and ends, given as viewport lines the element's top crosses
 * (`0.96` = entering at the bottom edge). The end is clamped to the last scroll position, so an element
 * near the foot of a page still finishes revealing. `offset` moves the line that is watched down into the
 * element, for a block whose content sits below its own top edge.
 */
export function revealRange(element: HTMLElement, startLine: number, endLine: number, offset: number | (() => number) = 0): { start: () => number; end: () => number } {
  const at = () => documentTop(element) + (typeof offset === "function" ? offset() : offset);
  const start = () => Math.max(0, at() - window.innerHeight * startLine);
  const end = () => {
    const ideal = at() - window.innerHeight * endLine;
    return Math.max(start() + 1, Math.min(ideal, ScrollTrigger.maxScroll(window)));
  };
  return { start, end };
}
