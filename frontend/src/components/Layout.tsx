import { useEffect, useId, useLayoutEffect, useMemo, useRef, type ReactNode } from "react";
import { motion, useInView, useMotionValue, useReducedMotion, useSpring } from "motion/react";
import { finePointer, prefersReducedMotion, revealRange, ScrollTrigger } from "../lib/gsap";
import { gsap } from "../lib/gsap";
import { type Figure, Stardust } from "./Stardust";

const CJK = /[\u2e80-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]/;
const EASE = [0.22, 1, 0.36, 1] as const;
const clamp01 = (value: number) => Math.max(0, Math.min(1, value));

/** Splits CJK text per character and Latin text per word, so words never break mid-way. */
function units(text: string): string[] {
  const out: string[] = [];
  let word = "";
  for (const ch of Array.from(text)) {
    if (CJK.test(ch) || /\s/.test(ch)) {
      if (word) {
        out.push(word);
        word = "";
      }
      out.push(ch);
    } else word += ch;
  }
  if (word) out.push(word);
  return out;
}

/**
 * Width of a string in em at the display font, with its tracking taken off,
 * so a title can be sized to sit on one line. Falls back to one em per character.
 */
export function displayEm(text: string): number {
  if (typeof document === "undefined") return Array.from(text).length;
  const font = getComputedStyle(document.documentElement).getPropertyValue("--font-display").trim();
  const context = document.createElement("canvas").getContext("2d");
  if (!font || !context) return Array.from(text).length;
  context.font = `600 100px ${font}`;
  return Math.max(1, context.measureText(text).width / 100 - 0.035 * (Array.from(text).length - 1));
}

/**
 * A title that resolves from blur, unit by unit. The plain text stays available to assistive technology.
 * On its own it plays on load; with `scrub` the units resolve in order as the title climbs the viewport.
 */
export function SplitChars({ text, delay = 0, className, scrub = false }: { text: string; delay?: number; className?: string; scrub?: boolean }) {
  const reduce = useReducedMotion();
  const ref = useRef<HTMLSpanElement>(null);
  const parts = useMemo(() => units(text), [text]);
  // Before first paint, so a title that is already at the bottom of the viewport never shows resolved.
  useLayoutEffect(() => {
    const el = ref.current;
    if (!scrub || !el || reduce) return;
    const chars = Array.from(el.querySelectorAll<HTMLElement>(".ch"));
    const total = chars.length;
    const ease = (value: number) => 1 - Math.pow(1 - value, 3);
    const paint = (progress: number) => {
      chars.forEach((ch, index) => {
        const start = (index / Math.max(total, 1)) * 0.62;
        const local = ease(clamp01((progress - start) / 0.38));
        ch.style.opacity = local.toFixed(3);
        ch.style.transform = `translateY(${((1 - local) * 0.45).toFixed(3)}em)`;
        ch.style.filter = local < 1 ? `blur(${((1 - local) * 12).toFixed(2)}px)` : "";
      });
    };
    paint(0);
    const trigger = ScrollTrigger.create({
      trigger: el,
      ...revealRange(el, 0.94, 0.56),
      scrub: 0.6,
      invalidateOnRefresh: true,
      onUpdate: (self) => paint(self.progress),
      onRefresh: (self) => paint(self.progress),
    });
    return () => {
      trigger.kill();
      chars.forEach((ch) => {
        ch.style.opacity = "";
        ch.style.transform = "";
        ch.style.filter = "";
      });
    };
  }, [scrub, reduce, parts]);

  return (
    <span ref={ref} className={`split ${scrub ? "scrub" : ""} ${className ?? ""}`}>
      <span className="sr-only">{text}</span>
      {parts.map((part, index) =>
        scrub ? (
          <span key={`${part}-${index}`} className="ch" aria-hidden="true">
            {part === " " ? "\u00a0" : part}
          </span>
        ) : (
          <motion.span
            key={`${part}-${index}`}
            className="ch"
            aria-hidden="true"
            initial={reduce ? false : { opacity: 0, y: "0.35em", filter: "blur(14px)" }}
            animate={{ opacity: 1, y: "0em", filter: "blur(0px)" }}
            transition={{ duration: 0.9, delay: delay + index * 0.05, ease: EASE }}
          >
            {part === " " ? "\u00a0" : part}
          </motion.span>
        ),
      )}
    </span>
  );
}

/** A number that counts up to its value the first time it is seen. */
export function Numeral({ value, className }: { value: number; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const shown = useRef(0);
  const inView = useInView(ref, { once: true, margin: "-40px 0px" });
  const reduce = useReducedMotion();

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const paint = (n: number) => {
      shown.current = n;
      el.textContent = n.toLocaleString("en-US");
    };
    const from = shown.current;
    if (reduce || !inView || from === value) {
      paint(value);
      return;
    }
    const state = { n: from };
    const tween = gsap.to(state, { n: value, duration: 1.8, ease: "power3.out", onUpdate: () => paint(Math.round(state.n)) });
    return () => {
      tween.kill();
    };
  }, [inView, value, reduce]);

  return (
    <span ref={ref} className={className}>
      {shown.current}
    </span>
  );
}

/** The heading of a section: a large serif title that sharpens as it is scrolled to, with its number behind it. */
export function SectionHead({ idx, title, hint, extra }: { idx?: string; title: string; hint?: ReactNode; extra?: ReactNode }) {
  return (
    <div className="shead">
      {idx && (
        <span className="shead-ghost display" aria-hidden="true">
          {idx}
        </span>
      )}
      <div className="shead-row">
        <h2 className="shead-title display">
          <SplitChars text={title} scrub />
        </h2>
        {hint && <span className="shead-hint mono">{hint}</span>}
      </div>
      {extra && <div className="shead-extra" data-reveal="rise">{extra}</div>}
    </div>
  );
}

/**
 * A quiet block of one sentence in large type: the one place on a page allowed to take up colour.
 * There is no band and no type: Stardust draws the sentence as dots over a wash, and `figure` says which
 * sentence, in which colours, over which wash.
 */
export function Interlude({ figure, note }: { figure: Figure; note?: ReactNode }) {
  return (
    <aside className="interlude" data-glare>
      <Stardust figure={figure} />
      <p className="sr-only">{figure.text}</p>
      {note && (
        <p className="interlude-note">
          <span className="idx" aria-hidden="true">注</span>
          {note}
        </p>
      )}
    </aside>
  );
}

/** Wraps a control so it leans a few pixels toward the pointer and settles back when the pointer leaves. */
export function Magnetic({ children, strength = 0.3 }: { children: ReactNode; strength?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const spring = { stiffness: 200, damping: 16, mass: 0.5 };
  const sx = useSpring(x, spring);
  const sy = useSpring(y, spring);

  useEffect(() => {
    const el = ref.current;
    if (!el || !finePointer() || prefersReducedMotion()) return;
    const move = (event: PointerEvent) => {
      const rect = el.getBoundingClientRect();
      const dx = event.clientX - (rect.left + rect.width / 2);
      const dy = event.clientY - (rect.top + rect.height / 2);
      const reach = Math.max(rect.width, rect.height) * 0.75 + 36;
      if (Math.hypot(dx, dy) < reach) {
        x.set(dx * strength);
        y.set(dy * strength);
      } else {
        x.set(0);
        y.set(0);
      }
    };
    const reset = () => {
      x.set(0);
      y.set(0);
    };
    window.addEventListener("pointermove", move, { passive: true });
    document.documentElement.addEventListener("mouseleave", reset);
    return () => {
      window.removeEventListener("pointermove", move);
      document.documentElement.removeEventListener("mouseleave", reset);
    };
  }, [strength, x, y]);

  return (
    <motion.div ref={ref} className="magnetic" style={{ x: sx, y: sy }}>
      {children}
    </motion.div>
  );
}

/** Scrolls to a part of the page and puts the cursor in its first field. */
export function focusSection(id: string): void {
  const el = document.getElementById(id);
  if (!el) return;
  el.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
  // A text field first; buttons inside the part (preset questions, chips) come last.
  const field =
    el.querySelector<HTMLElement>("textarea, input:not([type=checkbox]):not([type=radio]), select") ?? el.querySelector<HTMLElement>("button");
  if (!field) return;
  // The part is still resolving from the page while it scrolls in, and a hidden element cannot take the focus, so try again briefly.
  const started = performance.now();
  const attempt = () => {
    field.focus({ preventScroll: true });
    if (document.activeElement !== field && performance.now() - started < 3200) window.setTimeout(attempt, 160);
  };
  window.setTimeout(attempt, 450);
}

/**
 * A vertical index that doubles as navigation: chapters of a page, sections of a list, anchors of a form.
 * The highlight glides between rows.
 */
export function IndexNav({
  options,
  value,
  onChange,
  label = "索引",
}: {
  options: { value: string; label: string; count?: number }[];
  value?: string;
  onChange: (next: string) => void;
  label?: string;
}) {
  const id = useId();
  return (
    <nav className="index-nav" aria-label={label}>
      {options.map((option, index) => {
        const active = option.value === value;
        return (
          <button key={option.value} type="button" className={active ? "active" : ""} aria-current={active ? "true" : undefined} onClick={() => onChange(option.value)}>
            {active && <motion.span className="nav-ind" layoutId={id} transition={{ type: "spring", stiffness: 520, damping: 40 }} />}
            <span className="idx mono">{String(index + 1).padStart(2, "0")}</span>
            <span className="nav-label">{option.label}</span>
            {option.count !== undefined && <span className="nav-count mono">{option.count}</span>}
          </button>
        );
      })}
    </nav>
  );
}
