import { useEffect, useState } from "react";
import { motion, useMotionValue, useReducedMotion, useSpring } from "motion/react";
import { finePointer } from "../lib/gsap";

const INTERACTIVE = "a,button,[role=button],[role=switch],input,select,textarea,label,summary,[data-cursor]";

/**
 * A cool glint that follows the cursor and a ring that trails behind it, tightening on anything clickable.
 * The native cursor stays: it is still the precise pointer, this is only the light around it.
 */
export function Cursor() {
  const [enabled, setEnabled] = useState(false);
  const [visible, setVisible] = useState(false);
  const [hot, setHot] = useState(false);
  const reduce = useReducedMotion();
  const x = useMotionValue(-200);
  const y = useMotionValue(-200);
  const glintX = useSpring(x, { stiffness: 300, damping: 30, mass: 0.4 });
  const glintY = useSpring(y, { stiffness: 300, damping: 30, mass: 0.4 });
  const glowX = useSpring(x, { stiffness: 140, damping: 22, mass: 0.7 });
  const glowY = useSpring(y, { stiffness: 140, damping: 22, mass: 0.7 });
  const ringX = useSpring(x, { stiffness: 80, damping: 14, mass: 0.9 });
  const ringY = useSpring(y, { stiffness: 80, damping: 14, mass: 0.9 });

  useEffect(() => {
    if (reduce || !finePointer()) return;
    setEnabled(true);
    const onMove = (event: PointerEvent) => {
      x.set(event.clientX);
      y.set(event.clientY);
      setVisible(true);
      const target = event.target as Element | null;
      setHot(Boolean(target?.closest?.(INTERACTIVE)));
    };
    const onLeave = () => setVisible(false);
    window.addEventListener("pointermove", onMove, { passive: true });
    document.documentElement.addEventListener("mouseleave", onLeave);
    return () => {
      window.removeEventListener("pointermove", onMove);
      document.documentElement.removeEventListener("mouseleave", onLeave);
    };
  }, [x, y, reduce]);

  if (!enabled) return null;
  const state = visible ? "" : " hide";
  return (
    <>
      <motion.div className={`cursor-glow${state}`} style={{ x: glowX, y: glowY }} aria-hidden="true" />
      <motion.div className={`cursor-glint${state}`} style={{ x: glintX, y: glintY }} aria-hidden="true" />
      <motion.div className={`cursor-ring${hot ? " hot" : ""}${state}`} style={{ x: ringX, y: ringY }} aria-hidden="true" />
    </>
  );
}
