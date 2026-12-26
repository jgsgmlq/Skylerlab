import { useLayoutEffect, type RefObject } from "react";
import { gsap, prefersReducedMotion, revealRange, ScrollTrigger } from "../lib/gsap";

const revealed = new WeakSet<Element>();

/**
 * Reveals everything marked `data-reveal` inside `scope`, and nothing ever plays twice.
 *
 *   data-reveal            plays once, 1.5s, only after the element is well inside the viewport
 *   data-reveal="rise"     tied to the scrollbar: rises and fades in between two viewport lines
 *   data-reveal="scrub"    the same, and it also sharpens from a blur as it rises
 *
 * Whatever is already on screen when the scope mounts resolves on a timer instead.
 *
 * `scroller` is for a sheet that scrolls inside itself (ReadingLayer): the viewport lines are then lines of
 * that element, not of the window. With `quiet` what is on screen at mount is left as it is: the sheet
 * brings its content in as a whole.
 */
export function useReveal(scope: RefObject<HTMLElement | null>, deps: unknown[] = [], { scroller, quiet }: { scroller?: RefObject<HTMLElement | null>; quiet?: boolean } = {}) {
  // Before first paint: an element on screen at mount must never be seen resolved and then hidden again.
  useLayoutEffect(() => {
    const root = scope.current;
    if (!root) return;
    const items = Array.from(root.querySelectorAll<HTMLElement>("[data-reveal]")).filter((el) => !revealed.has(el));
    if (!items.length || prefersReducedMotion()) return;
    items.forEach((el) => revealed.add(el));
    const box = scroller?.current ?? null;

    const ctx = gsap.context(() => {
      const view = box ? box.clientHeight : window.innerHeight;
      const edge = box ? box.getBoundingClientRect().top : 0;
      const now: HTMLElement[] = [];
      const tied: HTMLElement[] = [];
      const once: HTMLElement[] = [];
      for (const el of items) {
        if (el.getBoundingClientRect().top - edge < view * 0.96) now.push(el);
        else if (el.dataset.reveal === "scrub" || el.dataset.reveal === "rise") tied.push(el);
        else once.push(el);
      }

      if (now.length && !quiet) {
        gsap.fromTo(
          now,
          { autoAlpha: 0, y: 36, filter: "blur(12px)" },
          { autoAlpha: 1, y: 0, filter: "blur(0px)", duration: 1.6, ease: "power3.out", stagger: 0.12, clearProps: "filter" },
        );
      }

      // Where an element sits in what the sheet scrolls, so its lines end where the sheet's scrolling does:
      // the last part of a text still finishes revealing.
      const depth = (el: HTMLElement) => el.getBoundingClientRect().top - (box?.getBoundingClientRect().top ?? 0) + (box?.scrollTop ?? 0);
      const lines = (el: HTMLElement) =>
        box
          ? {
              start: () => depth(el) - box.clientHeight * 0.96,
              end: () => Math.max(depth(el) - box.clientHeight * 0.96 + 1, Math.min(depth(el) - box.clientHeight * 0.56, box.scrollHeight - box.clientHeight)),
            }
          : revealRange(el, 0.96, 0.56);

      for (const el of tied) {
        const blur = el.dataset.reveal === "scrub";
        const trigger = { trigger: el, scroller: box ?? window, ...lines(el), scrub: 0.8, invalidateOnRefresh: true };
        if (blur) {
          gsap.fromTo(el, { autoAlpha: 0, y: 80, filter: "blur(18px)" }, { autoAlpha: 1, y: 0, filter: "blur(0px)", ease: "none", scrollTrigger: trigger });
        } else {
          gsap.fromTo(el, { autoAlpha: 0, y: 64 }, { autoAlpha: 1, y: 0, ease: "none", scrollTrigger: trigger });
        }
      }

      if (once.length) {
        gsap.set(once, { autoAlpha: 0, y: 64, filter: "blur(14px)" });
        ScrollTrigger.batch(once, {
          scroller: box ?? window,
          start: "top 88%",
          once: true,
          // A reader who jumps to the foot of a page (End, the scrollbar) passes everything that waits at once.
          // The stagger then has to shrink with the batch, or the last of forty items waits four seconds for its turn.
          onEnter: (batch) =>
            gsap.to(batch, { autoAlpha: 1, y: 0, filter: "blur(0px)", duration: 1.5, ease: "power3.out", stagger: Math.min(0.1, 0.6 / Math.max(batch.length, 1)), overwrite: true, clearProps: "filter" }),
        });
      }
    }, root);

    const timer = window.setTimeout(() => ScrollTrigger.refresh(), 80);
    // Each element waits at a scroll position computed when it was first seen. A fold above it moves the element
    // and not that position: the process log of a scan is open by default and thousands of pixels tall, and
    // folding it left every card below it blank until the reader had scrolled the log's height once more.
    // So the positions are computed again whenever the page's own size changes.
    let again = 0;
    const size = new ResizeObserver(() => {
      window.clearTimeout(again);
      again = window.setTimeout(() => ScrollTrigger.refresh(), 120);
    });
    size.observe(root);
    return () => {
      window.clearTimeout(timer);
      window.clearTimeout(again);
      size.disconnect();
      ctx.revert();
    };
    // The caller decides when the tree has changed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}
