import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { motion } from "motion/react";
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

/**
 * A sheet that opens over the page and takes almost the whole window, for reading a paper or a report.
 * Escape, the scrim and the corner cross close it. The page behind keeps its scroll position and gets
 * the focus back. Rendered through a portal, above the chrome and the dock.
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
  const close = useRef(onClose);
  close.current = onClose;
  const titleId = useId();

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
        initial={{ opacity: 0, y: 44, scale: 0.972 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: 28, scale: 0.982 }}
        transition={{ type: "spring", stiffness: 300, damping: 33 }}
      >
        <header className={`sheet-head ${mode}`}>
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
        </header>
        <div className="sheet-body" ref={body}>
          {children}
        </div>
      </motion.article>
    </div>,
    document.body,
  );
}
