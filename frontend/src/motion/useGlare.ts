import { useEffect } from "react";
import { finePointer } from "../lib/gsap";

/**
 * One delegated listener feeds every `[data-glare]` element with the cursor position (`--mx` / `--my`, in px),
 * and every `[data-tilt]` element with a small rotation (`--rx` / `--ry`). CSS does the drawing.
 */
export function useGlare() {
  useEffect(() => {
    if (!finePointer()) return;
    let frame = 0;
    let last: PointerEvent | null = null;

    const apply = () => {
      frame = 0;
      const event = last;
      if (!event) return;
      const target = event.target as Element | null;
      const el = target?.closest?.("[data-glare],[data-tilt]") as HTMLElement | null;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const x = event.clientX - rect.left;
      const y = event.clientY - rect.top;
      if (el.hasAttribute("data-glare")) {
        el.style.setProperty("--mx", `${x}px`);
        el.style.setProperty("--my", `${y}px`);
      }
      if (el.hasAttribute("data-tilt")) {
        el.style.setProperty("--rx", (((y / rect.height - 0.5) * -3.5)).toFixed(2) + "deg");
        el.style.setProperty("--ry", (((x / rect.width - 0.5) * 3.5)).toFixed(2) + "deg");
      }
    };

    const onMove = (event: PointerEvent) => {
      last = event;
      if (!frame) frame = requestAnimationFrame(apply);
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      window.removeEventListener("pointermove", onMove);
      cancelAnimationFrame(frame);
    };
  }, []);
}

/** Keeps the page still under an overlay. Layers may stack (a figure over a reading layer): the page
 *  stays still until the last of them closes. */
let locks = 0;
let overflowBefore = "";

export function useLockScroll(locked: boolean) {
  useEffect(() => {
    if (!locked) return;
    if (locks === 0) {
      overflowBefore = document.body.style.overflow;
      document.body.style.overflow = "hidden";
    }
    locks += 1;
    return () => {
      locks -= 1;
      if (locks === 0) document.body.style.overflow = overflowBefore;
    };
  }, [locked]);
}
