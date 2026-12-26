import { useEffect, useMemo, useRef, type CSSProperties, type ReactNode } from "react";
import { motion, useReducedMotion, type HTMLMotionProps, type TargetAndTransition } from "motion/react";
import { finePointer, gsap, prefersReducedMotion } from "../lib/gsap";
import { DUR, EASE } from "../motion/tokens";
import { Magnetic, SerifLine, SplitChars, displayEm } from "./Layout";
import { Scene, type SceneKind } from "./Scene";

type Entrance = Pick<HTMLMotionProps<"div">, "initial" | "animate" | "transition">;

/**
 * When each part of an opening comes in, in seconds after the page is mounted. The frost over a new page takes
 * about half a second to clear the title, so the title waits for it and the rest follow in reading order.
 */
const ORDER = { kicker: 0.4, title: 0.5, subtitle: 1.0, line: 1.15, action: 1.3, side: 1.3, cue: 1.9 };

/** An entrance for one part of the opening. Nothing moves when the system asks for less motion. */
function entrance(reduce: boolean | null, delay: number, from: TargetAndTransition, to: TargetAndTransition, duration: number = DUR.enter): Entrance {
  if (reduce) return { initial: false };
  return { initial: from, animate: to, transition: { duration, delay, ease: EASE } };
}
const fade = (reduce: boolean | null, delay: number) => entrance(reduce, delay, { opacity: 0 }, { opacity: 1 });
const rise = (reduce: boolean | null, delay: number, distance = 22, blur = "8px") =>
  entrance(reduce, delay, { opacity: 0, y: distance, filter: `blur(${blur})` }, { opacity: 1, y: 0, filter: "blur(0px)" }, 1.15);
/** Left to right, as if written. */
const wipe = (reduce: boolean | null, delay: number) => entrance(reduce, delay, { opacity: 0, clipPath: "inset(0 100% 0 0)" }, { opacity: 1, clipPath: "inset(0 0% 0 0)" }, 1);

/**
 * The opening of a module: a full-bleed scene, the title, one sentence and one thing to do.
 * The parts come in one after another, in reading order. Leaving it is a depth move: the scene lags behind while
 * the title lifts, sharpens away and tips back.
 *
 * A scene that answers the pointer (`sky`) reports it through `onSceneHover` and `onScenePick`; `overlay`
 * is drawn over the stage for the page to name what the pointer is on.
 */
export function PageHero({
  index,
  en,
  title,
  subtitle,
  line,
  kicker,
  action,
  scene,
  tall = false,
  id,
  overlay,
  sceneData,
  onSceneHover,
  onScenePick,
}: {
  index: string;
  en: string;
  title: string;
  /** A small italic line under the title, usually the module's English name. */
  subtitle?: string;
  line?: ReactNode;
  kicker?: ReactNode;
  action?: ReactNode;
  scene: SceneKind;
  /** `tall` fills the viewport; otherwise the next section peeks in at the bottom. */
  tall?: boolean;
  id?: string;
  /** Drawn over the stage, above the scene and the words. */
  overlay?: ReactNode;
  /** What the scene draws from, for a scene that takes data. */
  sceneData?: unknown;
  onSceneHover?: (index: number | null) => void;
  onScenePick?: (index: number) => void;
}) {
  const ref = useRef<HTMLElement>(null);
  const reduce = useReducedMotion();
  // the title is sized from its own width (in em) so it sits on one line in every window
  const titleEm = useMemo(() => displayEm(title).toFixed(2), [title]);

  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    const move = (event: PointerEvent) => {
      const rect = root.getBoundingClientRect();
      root.style.setProperty("--px", (((event.clientX - rect.left) / rect.width - 0.5) * 2).toFixed(3));
      root.style.setProperty("--py", (((event.clientY - rect.top) / rect.height - 0.5) * 2).toFixed(3));
    };
    const leave = () => {
      root.style.setProperty("--px", "0");
      root.style.setProperty("--py", "0");
    };
    const ctx = gsap.context(() => {
      if (prefersReducedMotion()) return;
      const out = { trigger: root, start: "top top", end: "bottom top", scrub: 0.8 };
      gsap.to(".phero-scene", { yPercent: 30, ease: "none", scrollTrigger: out });
      gsap.to(".phero-body", { yPercent: -34, rotateX: 14, autoAlpha: 0, filter: "blur(14px)", transformOrigin: "50% 100%", ease: "none", scrollTrigger: out });
      gsap.to(".phero-side, .phero-cue, .phero-shade", { autoAlpha: 0, ease: "none", scrollTrigger: { ...out, end: "45% top" } });
    }, root);
    if (finePointer()) {
      root.addEventListener("pointermove", move, { passive: true });
      root.addEventListener("pointerleave", leave);
    }
    return () => {
      ctx.revert();
      root.removeEventListener("pointermove", move);
      root.removeEventListener("pointerleave", leave);
    };
  }, []);

  return (
    <section id={id} className={`phero ${tall ? "tall" : ""}`} ref={ref} aria-label={title}>
      <div className="phero-stage">
        <div className="phero-scene">
          <Scene kind={scene} data={sceneData} onHover={onSceneHover} onPick={onScenePick} />
        </div>
        <div className="phero-shade" aria-hidden="true" />
        {/* the scene's exit fades these wrappers; what is inside them has its own entrance */}
        <span className="phero-side" aria-hidden="true">
          <motion.span className="phero-side-in mono" {...fade(reduce, ORDER.side)}>
            {index} / {en}
          </motion.span>
        </span>
        <div className="phero-body">
          {kicker && (
            <motion.div className="phero-kicker mono" {...wipe(reduce, ORDER.kicker)}>
              {kicker}
            </motion.div>
          )}
          <h1 className="phero-title display" style={{ "--title-em": titleEm } as CSSProperties}>
            <SplitChars text={title} delay={ORDER.title} gather />
          </h1>
          {subtitle && (
            <span className="phero-en serif">
              <SerifLine text={subtitle} delay={ORDER.subtitle} />
            </span>
          )}
          {line && (
            <motion.p className="phero-line" {...rise(reduce, ORDER.line)}>
              {line}
            </motion.p>
          )}
          {action && (
            <motion.div className="phero-action" {...rise(reduce, ORDER.action, 18, "6px")}>
              <Magnetic>{action}</Magnetic>
            </motion.div>
          )}
        </div>
        <div className="phero-cue" aria-hidden="true">
          <motion.div className="phero-cue-in mono" {...fade(reduce, ORDER.cue)}>
            <i />
            <span>滚动</span>
          </motion.div>
        </div>
        {overlay}
      </div>
    </section>
  );
}
