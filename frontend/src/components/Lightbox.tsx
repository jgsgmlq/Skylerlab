import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "motion/react";
import { useLockScroll } from "../motion/useGlare";
import { EASE } from "../motion/tokens";
import { Icon, IconButton } from "./ui";

/** Something in a text that is worth a closer look: a picture, or a diagram rendered from code. */
export interface Figure {
  type: "image" | "diagram";
  /** The address of a picture. */
  src?: string;
  /** The text that stands in for a picture. */
  caption?: string;
  /** The markup of a diagram, as its renderer produced it. */
  html?: string;
}

/** The size a diagram was drawn at, read from its viewBox; null when it does not say. */
function drawnSize(html: string): { w: number; h: number } | null {
  const box = /viewBox="[\d.\s-]*?([\d.]+)\s+([\d.]+)"/.exec(html);
  return box ? { w: Number(box[1]), h: Number(box[2]) } : null;
}

/**
 * A copy of a diagram with other ids. Every id inside it and every selector of its style sheet are built
 * from the id of its root, so one substitution renames them all and the copy keeps the styles of the original.
 */
function renamed(html: string): string {
  const root = /<svg[^>]*\sid="([^"]+)"/.exec(html)?.[1];
  return root ? html.split(root).join(`lightbox-${root}`) : html;
}

/** The space a figure may fill: most of the window, below the bar with the controls. */
function useStage(): { w: number; h: number } {
  const measure = () => ({ w: Math.round(window.innerWidth * 0.9), h: Math.round(window.innerHeight * 0.78) });
  const [stage, setStage] = useState(measure);
  useEffect(() => {
    const onResize = () => setStage(measure());
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return stage;
}

/**
 * Shows one figure of a text over everything else, as large as the window allows. A click on the figure,
 * or the button, switches between fitting the window and the original size (then the stage scrolls).
 * Escape and the backdrop close it. The arrow keys and the side buttons move between the figures of one text.
 *
 * A picture starts fitted to the window. A diagram starts fitted only while that leaves it at 80 % or more
 * of its size: its labels are text, and smaller than that they cannot be read.
 */
export function Lightbox({ figures, index, onIndex, onClose }: { figures: Figure[]; index: number; onIndex: (next: number) => void; onClose: () => void }) {
  useLockScroll(true);
  const figure = figures[index];
  const many = figures.length > 1;
  const stage = useStage();
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null);
  const close = useRef(onClose);
  close.current = onClose;

  const drawn = figure?.type === "diagram" ? drawnSize(figure.html ?? "") : natural;
  const fitScale = drawn ? Math.min(1, stage.w / drawn.w, stage.h / drawn.h) : 1;
  const enlargable = drawn ? drawn.w > stage.w || drawn.h > stage.h : true;
  const fitted = figure?.type === "image" || fitScale >= 0.8;

  // which size is shown, kept per figure so that moving to another figure starts that one over
  const [view, setView] = useState<{ figure: Figure | null; actual: boolean }>({ figure: null, actual: false });
  const actual = view.figure === figure ? view.actual : !fitted;
  const show = (next: boolean) => setView({ figure, actual: next });

  useEffect(() => {
    setNatural(null);
  }, [figure]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // The palette is above this layer and handles Escape itself.
      if (document.querySelector(".palette")) return;
      if (event.key === "Escape") close.current();
      else if (event.key === "ArrowRight") onIndex((index + 1) % figures.length);
      else if (event.key === "ArrowLeft") onIndex((index - 1 + figures.length) % figures.length);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [index, figures.length, onIndex]);

  if (!figure) return null;

  const previous = () => onIndex((index - 1 + figures.length) % figures.length);
  const next = () => onIndex((index + 1) % figures.length);
  // A diagram is drawn at a fixed size, so the width it is shown at is worked out here.
  const width = drawn && !actual && fitScale < 1 ? Math.floor(Math.min(stage.w, (stage.h * drawn.w) / drawn.h)) : drawn?.w;

  return createPortal(
    <div className="overlay lightbox" role="dialog" aria-modal="true" aria-label={figure.caption || "查看大图"}>
      <motion.div className="lightbox-backdrop" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.25 }} onClick={onClose} />
      <div className="lightbox-bar">
        <div className="row" style={{ gap: 12, minWidth: 0 }}>
          {many && <span className="mono lightbox-count">{`${index + 1} / ${figures.length}`}</span>}
          {figure.caption && <span className="lightbox-caption">{figure.caption}</span>}
        </div>
        <div className="row" style={{ gap: 8 }}>
          {enlargable && (
            <button type="button" className="btn small" onClick={() => show(!actual)}>
              {actual ? "适应窗口" : "原始大小"}
            </button>
          )}
          {figure.src && (
            <a className="btn small" href={figure.src} target="_blank" rel="noreferrer">
              打开原图
            </a>
          )}
          <IconButton icon="close" label="关闭（Esc）" onClick={onClose} />
        </div>
      </div>
      <AnimatePresence mode="wait" initial={false}>
        <motion.div
          key={index}
          className={`lightbox-stage ${actual ? "actual" : ""}`}
          initial={{ opacity: 0, scale: 0.965 }}
          animate={{ opacity: 1, scale: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.35, ease: EASE }}
          onClick={(event) => {
            if (event.target === event.currentTarget) onClose();
          }}
        >
          {figure.type === "image" ? (
            <img
              src={figure.src}
              alt={figure.caption ?? ""}
              onLoad={(event) => setNatural({ w: event.currentTarget.naturalWidth, h: event.currentTarget.naturalHeight })}
              onClick={() => enlargable && show(!actual)}
            />
          ) : (
            // Markup of the diagram renderer, which runs with securityLevel "strict"; the page already shows the same.
            <div
              className="lightbox-diagram"
              style={width ? { width } : undefined}
              dangerouslySetInnerHTML={{ __html: renamed(figure.html ?? "") }}
              onClick={() => enlargable && show(!actual)}
            />
          )}
        </motion.div>
      </AnimatePresence>
      {many && (
        <>
          <button type="button" className="icon-btn lightbox-nav prev" aria-label="上一张" onClick={previous}>
            <Icon name="chevron" />
          </button>
          <button type="button" className="icon-btn lightbox-nav next" aria-label="下一张" onClick={next}>
            <Icon name="chevron" />
          </button>
        </>
      )}
      <p className="lightbox-hint mono">{enlargable ? `点击${figure.type === "image" ? "图片" : "图表"}切换大小 · ` : ""}Esc 关闭{many ? " · ← → 切换" : ""}</p>
    </div>,
    document.body,
  );
}
