import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { animate, motion, useMotionValue, useReducedMotion, type AnimationPlaybackControls } from "motion/react";
import { takeOrigin } from "../motion/origin";
import { useReveal } from "../motion/useReveal";
import { EASE, EASE_IN, EASE_IO, SPRING } from "../motion/tokens";
import { useLockScroll } from "../motion/useGlare";
import { IconButton, Segmented } from "./ui";

/** How much of its head a sheet shows. A long title can take the room the text needs, so the reader chooses. */
type TitleMode = "full" | "compact" | "hidden";
const TITLE_KEY = "hub-sheet-title";
const TITLE_MODES: { value: TitleMode; label: string; title: string }[] = [
  { value: "full", label: "完整", title: "标题、来源和日期全部显示" },
  { value: "compact", label: "紧凑", title: "标题缩成一行，不显示来源和日期" },
  { value: "hidden", label: "隐藏", title: "不显示标题，正文占满" },
];

function readTitleMode(): TitleMode {
  const saved = window.localStorage.getItem(TITLE_KEY);
  return saved === "compact" || saved === "hidden" ? saved : "full";
}

/** The layout box of an element: where it sits before any transform, which is what a sheet's own box is. */
function layoutBox(el: HTMLElement) {
  return { left: el.offsetLeft, top: el.offsetTop, width: el.offsetWidth, height: el.offsetHeight };
}

/** The corner radius an element shows, in pixels, cut at 24 so a pill does not ask for a round sheet. */
function cornerOf(el: HTMLElement): number {
  return Math.min(parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0, 24);
}

/**
 * A sheet that opens over the page and takes almost the whole window, for reading a paper or a report.
 * Escape, the scrim and the corner cross close it. The page behind keeps its scroll position and gets
 * the focus back. Rendered through a portal, above the chrome and the dock.
 *
 * The sheet grows out of what opened it: it starts on that element's rectangle, a card or a link, and
 * springs to its own, its content fading in on the way. On close it shrinks back into the same element.
 * Without a known origin (the address was typed, the page was reloaded) it rises as a sheet.
 *
 * A control at the top right sets how much of the head is shown (see `TitleMode`). The choice is kept
 * from one sheet to the next.
 */
export function ReadingLayer({
  onClose,
  resetKey,
  tools,
  corner,
  title,
  meta,
  actions,
  tabs,
  children,
}: {
  onClose: () => void;
  /** When it changes (another paper, another tab) the sheet is read from the top again. */
  resetKey?: string;
  /** Badges and the like, at the top left. */
  tools?: ReactNode;
  /** A control that belongs to the whole sheet, next to the cross. */
  corner?: ReactNode;
  title: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  tabs?: ReactNode;
  children: ReactNode;
}) {
  useLockScroll(true);
  const sheet = useRef<HTMLElement | null>(null);
  const body = useRef<HTMLDivElement | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const origin = useRef<HTMLElement | null>(null);
  const opening = useRef<AnimationPlaybackControls[]>([]);
  const close = useRef(onClose);
  close.current = onClose;
  const titleId = useId();
  const reduce = useReducedMotion();

  // Where the sheet is drawn from what opened it. x, y and the two scales carry it from that rectangle to its
  // own; `show` is the sheet itself, `ready` its content, which waits until the sheet is on its way.
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const scaleX = useMotionValue(1);
  const scaleY = useMotionValue(1);
  const radius = useMotionValue(18);
  const show = useMotionValue(1);
  const ready = useMotionValue(1);

  // Before first paint, so the sheet is never seen at rest and then moved to its origin.
  useLayoutEffect(() => {
    const el = sheet.current;
    if (!el || reduce) return;
    const from = takeOrigin();
    origin.current = from;
    const spring = { ...SPRING.sheet };
    const run: AnimationPlaybackControls[] = [];
    if (from) {
      const box = layoutBox(el);
      const rect = from.getBoundingClientRect();
      if (rect.width > 8 && rect.height > 8 && box.width > 0 && box.height > 0) {
        x.set(rect.left - box.left);
        y.set(rect.top - box.top);
        scaleX.set(rect.width / box.width);
        scaleY.set(rect.height / box.height);
        radius.set(cornerOf(from) / Math.max(rect.width / box.width, 0.2));
        show.set(0);
        ready.set(0);
        run.push(
          animate(x, 0, spring),
          animate(y, 0, spring),
          animate(scaleX, 1, spring),
          animate(scaleY, 1, spring),
          animate(radius, cornerOf(el), spring),
          animate(show, 1, { duration: 0.22, ease: EASE }),
          animate(ready, 1, { duration: 0.45, delay: 0.2, ease: EASE }),
        );
      }
    }
    if (!run.length) {
      y.set(44);
      scaleX.set(0.972);
      scaleY.set(0.972);
      show.set(0);
      ready.set(0);
      run.push(
        animate(y, 0, spring),
        animate(scaleX, 1, spring),
        animate(scaleY, 1, spring),
        animate(show, 1, { duration: 0.3, ease: EASE }),
        animate(ready, 1, { duration: 0.4, delay: 0.08, ease: EASE }),
      );
    }
    opening.current = run;
    return () => {
      run.forEach((control) => control.stop());
    };
    // The sheet arrives once; its content may change without arriving again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /** Where the sheet goes when it closes: back into what opened it, if that is still on the page. */
  const back = () => {
    opening.current.forEach((control) => control.stop());
    void animate(ready, 0, { duration: 0.14, ease: EASE_IN });
    const el = sheet.current;
    const to = origin.current;
    if (!el || !to || !to.isConnected) return { y: 16, scaleX: 0.985, scaleY: 0.985, opacity: 0, transition: { duration: 0.2, ease: EASE_IN } };
    const box = layoutBox(el);
    const rect = to.getBoundingClientRect();
    const across = rect.width / box.width;
    return {
      x: rect.left - box.left,
      y: rect.top - box.top,
      scaleX: across,
      scaleY: rect.height / box.height,
      borderRadius: cornerOf(to) / Math.max(across, 0.2),
      // the sheet holds while it shrinks, then thins out over the last third, so what it shrinks into shows through
      opacity: [1, 1, 0.85, 0],
      transition: { duration: 0.46, times: [0, 0.6, 0.85, 1], ease: EASE_IO },
    };
  };

  useEffect(() => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    sheet.current?.focus({ preventScroll: true });
    // A layer above this one (a figure, the palette) handles Escape itself; it stays in the document while it leaves.
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !document.querySelector(".lightbox, .palette")) close.current();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      opener.current?.focus({ preventScroll: true });
    };
  }, []);

  useEffect(() => {
    if (body.current) body.current.scrollTop = 0;
  }, [resetKey]);

  // What is marked for a reveal inside the sheet reveals as the sheet is read: its body is the viewport.
  useReveal(body, [resetKey], { scroller: body, quiet: true });

  const [mode, setMode] = useState<TitleMode>(readTitleMode);
  useEffect(() => {
    window.localStorage.setItem(TITLE_KEY, mode);
  }, [mode]);

  return createPortal(
    <div className="overlay reading">
      <motion.div className="scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.35 }} onClick={onClose} />
      <motion.article
        ref={sheet}
        className="sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        style={{ x, y, scaleX, scaleY, borderRadius: radius, opacity: show, transformOrigin: "0 0" }}
        initial={false}
        exit="back"
        variants={{ back }}
      >
        <motion.header className={`sheet-head ${mode}`} style={{ opacity: ready }}>
          <div className="row between sheet-tools">
            <div className="row wrap" style={{ gap: 6 }}>
              {mode === "hidden" ? null : tools}
            </div>
            <div className="sheet-mode">
              <Segmented value={mode} options={TITLE_MODES} onChange={setMode} />
            </div>
            <div className="row sheet-controls" style={{ gap: 4 }}>
              {corner}
              <IconButton icon="close" label="关闭（Esc）" onClick={onClose} />
            </div>
          </div>
          <div className="sheet-lead">
            <h2
              id={titleId}
              className="sheet-title display"
              // A title cut to one line can still be read in full by resting on it.
              title={mode === "compact" && typeof title === "string" ? title : undefined}
            >
              {title}
            </h2>
            {mode === "full" && meta && <div className="sheet-meta mono">{meta}</div>}
            {mode !== "hidden" && actions && <div className="sheet-actions">{actions}</div>}
          </div>
          {tabs}
        </motion.header>
        <motion.div className="sheet-body" ref={body} style={{ opacity: ready }}>
          {children}
        </motion.div>
      </motion.article>
    </div>,
    document.body,
  );
}
