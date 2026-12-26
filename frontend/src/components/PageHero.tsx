import { useEffect, useMemo, useRef, type CSSProperties, type ReactNode } from "react";
import { finePointer, gsap, prefersReducedMotion } from "../lib/gsap";
import { Magnetic, SplitChars, displayEm } from "./Layout";
import { Scene, type SceneKind } from "./Scene";

/**
 * The opening of a module: a full-bleed scene, the title, one sentence and one thing to do.
 * Leaving it is a depth move: the scene lags behind while the title lifts, sharpens away and tips back.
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
        <span className="phero-side mono" aria-hidden="true">
          {index} / {en}
        </span>
        <div className="phero-body">
          {kicker && <div className="phero-kicker mono">{kicker}</div>}
          <h1 className="phero-title display" style={{ "--title-em": titleEm } as CSSProperties}>
            <SplitChars text={title} delay={0.55} />
          </h1>
          {subtitle && <span className="phero-en display">{subtitle}</span>}
          {line && <p className="phero-line display">{line}</p>}
          {action && (
            <div className="phero-action">
              <Magnetic>{action}</Magnetic>
            </div>
          )}
        </div>
        <div className="phero-cue mono" aria-hidden="true">
          <i />
          <span>滚动</span>
        </div>
        {overlay}
      </div>
    </section>
  );
}
