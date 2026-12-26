import { useEffect, useRef } from "react";
import { useReducedMotion } from "motion/react";

interface Grain {
  x: number;
  y: number;
  z: number;
  r: number;
  vx: number;
  vy: number;
  a: number;
  ph: number;
}

const LINK = 104;
const REPEL = 150;

/**
 * Snow dust drifting up the page: a few dozen grains per screen, a faint constellation where they come close,
 * and a soft push away from the cursor. Drawn on one canvas behind everything; paused when the tab is hidden.
 */
export function Particles({ theme }: { theme: "light" | "dark" }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const reduce = useReducedMotion();

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    let width = 0;
    let height = 0;
    let frame = 0;
    let clock = 0;
    let running = true;
    let grains: Grain[] = [];
    const mouse = { x: -9999, y: -9999 };

    const spawn = (grain: Grain, anywhere: boolean) => {
      grain.z = 0.25 + Math.random() * 0.75;
      grain.x = Math.random() * width;
      grain.y = anywhere ? Math.random() * height : height + 12;
      grain.r = 0.5 + grain.z * 1.25;
      grain.vx = (Math.random() - 0.5) * 0.14 * grain.z;
      grain.vy = -(0.05 + Math.random() * 0.2) * grain.z;
      grain.a = 0.25 + Math.random() * 0.5;
      grain.ph = Math.random() * Math.PI * 2;
    };

    const resize = () => {
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const count = Math.min(150, Math.round((width * height) / 15000));
      grains = Array.from({ length: count }, () => {
        const grain: Grain = { x: 0, y: 0, z: 0, r: 0, vx: 0, vy: 0, a: 0, ph: 0 };
        spawn(grain, true);
        return grain;
      });
    };

    const draw = () => {
      clock += 0.006;
      ctx.clearRect(0, 0, width, height);
      const frost = theme === "dark" ? "230,238,242" : "16,34,44";
      const glacier = theme === "dark" ? "111,224,210" : "8,125,115";

      for (const grain of grains) {
        grain.x += grain.vx + Math.sin(clock * 2 + grain.ph) * 0.1 * grain.z;
        grain.y += grain.vy;
        const dx = grain.x - mouse.x;
        const dy = grain.y - mouse.y;
        const d2 = dx * dx + dy * dy;
        if (d2 < REPEL * REPEL && d2 > 0.01) {
          const d = Math.sqrt(d2);
          const push = ((REPEL - d) / REPEL) * 0.7 * grain.z;
          grain.x += (dx / d) * push;
          grain.y += (dy / d) * push;
        }
        if (grain.y < -14 || grain.x < -14 || grain.x > width + 14) spawn(grain, false);
      }

      ctx.lineWidth = 0.6;
      for (let i = 0; i < grains.length; i++) {
        const a = grains[i];
        for (let j = i + 1; j < grains.length; j++) {
          const b = grains[j];
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          const d2 = dx * dx + dy * dy;
          if (d2 > LINK * LINK) continue;
          const alpha = (1 - Math.sqrt(d2) / LINK) * 0.16 * Math.min(a.z, b.z);
          ctx.strokeStyle = `rgba(${glacier},${alpha.toFixed(3)})`;
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(b.x, b.y);
          ctx.stroke();
        }
      }

      for (const grain of grains) {
        const twinkle = 0.65 + 0.35 * Math.sin(clock * 6 + grain.ph);
        const accent = grain.ph > 5.4;
        ctx.beginPath();
        ctx.arc(grain.x, grain.y, grain.r, 0, Math.PI * 2);
        ctx.fillStyle = accent ? `rgba(${glacier},${(grain.a * twinkle * 0.9).toFixed(3)})` : `rgba(${frost},${(grain.a * twinkle * 0.5).toFixed(3)})`;
        ctx.fill();
      }

      if (running && !reduce) frame = requestAnimationFrame(draw);
    };

    const onMove = (event: PointerEvent) => {
      mouse.x = event.clientX;
      mouse.y = event.clientY;
    };
    const onVisibility = () => {
      running = !document.hidden;
      cancelAnimationFrame(frame);
      frame = running && !reduce ? requestAnimationFrame(draw) : 0;
    };

    resize();
    frame = reduce ? 0 : requestAnimationFrame(draw);
    if (reduce) draw();
    window.addEventListener("resize", resize);
    window.addEventListener("pointermove", onMove, { passive: true });
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", resize);
      window.removeEventListener("pointermove", onMove);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [theme, reduce]);

  return <canvas ref={ref} className="particles" aria-hidden="true" />;
}
