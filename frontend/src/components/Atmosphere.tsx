import { useEffect, useRef } from "react";
import { useReducedMotion } from "motion/react";
import { Particles } from "./Particles";

/**
 * Everything behind the page: three slow aurora washes, a lamp of light that travels down as the reader does,
 * the snow dust, hairline column guides and a fine grain. None of it takes pointer events.
 */
export function Atmosphere({ theme }: { theme: "light" | "dark" }) {
  const ref = useRef<HTMLDivElement>(null);
  const reduce = useReducedMotion();

  // `--scroll` (0..1 through the document) moves the washes, shifts their colour and carries the lamp.
  useEffect(() => {
    const el = ref.current;
    if (!el || reduce) return;
    let frame = 0;
    const update = () => {
      frame = 0;
      const max = document.documentElement.scrollHeight - window.innerHeight;
      el.style.setProperty("--scroll", (max > 0 ? Math.min(1, window.scrollY / max) : 0).toFixed(4));
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    update();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, [reduce]);

  return (
    <div className="atmo" ref={ref} aria-hidden="true">
      <div className="atmo-washes">
        <div className="atmo-wash a" />
        <div className="atmo-wash b" />
        <div className="atmo-wash c" />
      </div>
      <div className="atmo-lamp" />
      <Particles theme={theme} />
      <div className="atmo-guides">
        <i />
        <i />
        <i />
      </div>
      <div className="atmo-grain" />
      <div className="atmo-vignette" />
    </div>
  );
}
