/**
 * The motion of the Hub in one place. The curves are the ones of `--ease-*` in tokens.css, so a transition in a
 * stylesheet and an animation here arrive the same way.
 */
/** Arrives: fast at first, then a long settle. Entrances. */
export const EASE = [0.22, 1, 0.36, 1] as const;
/** Leaves. */
export const EASE_IN = [0.55, 0.06, 0.68, 0.19] as const;
/** Changes place at an even pace: a wipe, a sheet that shrinks back into what opened it. */
export const EASE_IO = [0.76, 0, 0.24, 1] as const;

export const DUR = { fast: 0.14, base: 0.24, slow: 0.42, enter: 0.9, page: 1.25 } as const;

/** Five springs, one job each: two things that do the same job move the same way. */
export const SPRING = {
  /** A control that gives when pressed. */
  tap: { type: "spring", stiffness: 520, damping: 34 },
  /** A highlight that slides from one item to the next. */
  glide: { type: "spring", stiffness: 420, damping: 36 },
  /** A sheet, a dialog or a palette that opens over the page. */
  sheet: { type: "spring", stiffness: 300, damping: 33 },
  /** Something that appears and is meant to be noticed: a toast, a message. */
  pop: { type: "spring", stiffness: 440, damping: 32 },
  /** A point that lands with a small bounce. */
  bounce: { type: "spring", stiffness: 300, damping: 18 },
  /** A control that leans toward the pointer. */
  pull: { type: "spring", stiffness: 200, damping: 16, mass: 0.5 },
} as const;
