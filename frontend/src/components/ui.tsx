import { useId, type ReactNode } from "react";
import { AnimatePresence, motion, type HTMLMotionProps } from "motion/react";
import { labels } from "../format";
import { useApp } from "../store";

const PATHS: Record<string, ReactNode> = {
  dashboard: <path d="M3 13.5 10 7l3.5 3 7-7M3 20h18M3 20v-6.5m18 6.5V9" />,
  radar: (
    <>
      <circle cx="12" cy="12" r="9" />
      <circle cx="12" cy="12" r="4.5" />
      <path d="M12 12 18 6" />
    </>
  ),
  agents: (
    <>
      <circle cx="9" cy="8" r="3" />
      <path d="M3 20c0-3.5 2.5-6 6-6s6 2.5 6 6M17 4v4M15 6h4" />
    </>
  ),
  research: (
    <>
      <path d="M9 3h6M10 3v6l-5 9.5A2 2 0 0 0 6.8 21h10.4a2 2 0 0 0 1.8-2.5L14 9V3" />
      <path d="M7.5 15h9" />
    </>
  ),
  tutor: (
    <>
      <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z" />
      <path d="M4 20.5A2.5 2.5 0 0 1 6.5 18H20M8 7h8M8 10.5h5" />
    </>
  ),
  library: <path d="M4 4h4v16H4zM10 4h4v16h-4zM16.5 5.5 20 5l2 15-3.5.5z" />,
  settings: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.6-1.1 1.7 1.7 0 0 0-.3-1.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.9.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.9-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.9v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" />
    </>
  ),
  sun: (
    <>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </>
  ),
  moon: <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />,
  star: <path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-2.9-5.6 2.9 1.1-6.2L3 9.6l6.2-.9z" />,
  external: <path d="M14 4h6v6M20 4 10 14M18 13v6H5V6h6" />,
  search: (
    <>
      <circle cx="11" cy="11" r="7" />
      <path d="m20 20-3.5-3.5" />
    </>
  ),
  spark: <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.9 2.1L22 19l-2.1.9L19 22l-.9-2.1L16 19l2.1-.9z" />,
  close: <path d="M6 6l12 12M18 6 6 18" />,
  refresh: <path d="M20 11A8 8 0 0 0 6.2 6.2L4 8.5M4 13a8 8 0 0 0 13.8 4.8L20 15.5M4 4v4.5h4.5M20 20v-4.5h-4.5" />,
  download: <path d="M12 3v12M7 10l5 5 5-5M4 20h16" />,
  plus: <path d="M12 5v14M5 12h14" />,
  trash: <path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6" />,
  link: <path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" />,
  doc: <path d="M6 3h9l4 4v14H6zM15 3v4h4M9 12h7M9 16h7" />,
  arrow: <path d="M5 12h14M13 6l6 6-6 6" />,
  check: <path d="m5 12 4.5 4.5L19 7" />,
  chevron: <path d="m6 9 6 6 6-6" />,
  pause: <path d="M9 5v14M15 5v14" />,
  play: <path d="M7 5v14l11-7z" />,
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  command: <path d="M9 9V6a3 3 0 1 0-3 3h3zm0 0h6m-6 0v6m6-6V6a3 3 0 1 1 3 3h-3zm0 6v3a3 3 0 1 0 3-3h-3zm0 0H9m0 0v3a3 3 0 1 1-3-3h3z" />,
  hash: <path d="M5 9h14M5 15h14M10 4 8 20M16 4l-2 16" />,
  bolt: <path d="M13 2 4 14h7l-1 8 9-12h-7z" />,
  pen: <path d="M4 20h4l10-10-4-4L4 16v4zM13 7l4 4" />,
  layers: <path d="m12 3 9 5-9 5-9-5zM3 13l9 5 9-5M3 17l9 5 9-5" />,
  tree: (
    <>
      <circle cx="12" cy="5" r="2.4" />
      <circle cx="5.5" cy="18.5" r="2.4" />
      <circle cx="18.5" cy="18.5" r="2.4" />
      <path d="M12 7.4v4.1M12 11.5 5.5 16.1M12 11.5l6.5 4.6" />
    </>
  ),
  slides: (
    <>
      <path d="M3 5h18v12H3z" />
      <path d="M7 9h6M7 12.5h9M12 17v3M9.5 20h5" />
    </>
  ),
};

export function Icon({ name, className }: { name: string; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
      {PATHS[name] ?? PATHS.dashboard}
    </svg>
  );
}

type BtnProps = HTMLMotionProps<"button"> & {
  variant?: "default" | "primary" | "ghost" | "danger";
  size?: "default" | "small" | "large";
  icon?: string;
  on?: boolean;
  block?: boolean;
};

const SPRING = { type: "spring", stiffness: 520, damping: 34 } as const;

export function Btn({ variant = "default", size = "default", icon, on, block, className, children, ...rest }: BtnProps) {
  const classes = ["btn", variant !== "default" && variant, size !== "default" && size, on && "on", block && "block", className].filter(Boolean).join(" ");
  return (
    <motion.button type="button" className={classes} whileTap={{ scale: 0.97 }} transition={SPRING} {...rest}>
      {icon && <Icon name={icon} />}
      {children as ReactNode}
    </motion.button>
  );
}

export function IconButton({ icon, label, on, className, ...rest }: { icon: string; label: string; on?: boolean } & HTMLMotionProps<"button">) {
  return (
    <motion.button
      type="button"
      className={["icon-btn", on && "on", className].filter(Boolean).join(" ")}
      title={label}
      aria-label={label}
      whileTap={{ scale: 0.9 }}
      transition={SPRING}
      {...rest}
    >
      <Icon name={icon} />
    </motion.button>
  );
}

export function Badge({ tone = "", children, title, className }: { tone?: string; children: ReactNode; title?: string; className?: string }) {
  return (
    <span className={`badge mono ${tone} ${className ?? ""}`} title={title}>
      {tone === "live" && <i className="pulse-dot" />}
      {children}
    </span>
  );
}

/** A soft frosted block of content. `idx` is the small monospace index in the header. */
export function Panel({
  title,
  hint,
  actions,
  idx,
  tilt,
  reveal,
  children,
  className,
  flush,
  id,
}: {
  title?: ReactNode;
  hint?: ReactNode;
  actions?: ReactNode;
  idx?: string;
  tilt?: boolean;
  /** Rises into place as it is scrolled to. */
  reveal?: boolean;
  children: ReactNode;
  className?: string;
  flush?: boolean;
  id?: string;
}) {
  return (
    <section id={id} className={`panel ${className ?? ""}`} data-glare="" data-tilt={tilt ? "" : undefined} data-reveal={reveal ? "rise" : undefined}>
      {(title || actions) && (
        <header className="panel-head">
          <div className="panel-heading">
            {idx && <span className="idx mono">{idx}</span>}
            {title && <h2 className="panel-title">{title}</h2>}
            {hint && <div className="panel-hint mono">{hint}</div>}
          </div>
          {actions && <div className="row panel-actions">{actions}</div>}
        </header>
      )}
      <div className={`panel-body ${flush ? "flush" : ""}`}>{children}</div>
    </section>
  );
}

export function Empty({ title, children, actions }: { title: string; children?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="empty" data-reveal>
      <span className="empty-glyph mono">∅</span>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {actions && <div className="row">{actions}</div>}
    </div>
  );
}

export function Banner({ tone = "info", children, actions }: { tone?: "info" | "warn" | "danger"; children: ReactNode; actions?: ReactNode }) {
  return (
    <div className={`banner ${tone === "info" ? "" : tone}`} data-reveal>
      <div className="banner-text">{children}</div>
      {actions && <div className="row">{actions}</div>}
    </div>
  );
}

export function Spinner({ large = false }: { large?: boolean }) {
  return <span className={`spinner ${large ? "lg" : ""}`} aria-label="加载中" />;
}

/** Hairline blocks that stand in for content while it loads. */
export function Skeleton({ lines = 3, title = true }: { lines?: number; title?: boolean }) {
  return (
    <div className="skeleton" aria-busy="true" aria-label="加载中">
      {title && <i className="sk t" />}
      {Array.from({ length: lines }, (_, index) => <i key={index} className="sk" style={{ width: `${92 - index * 9}%` }} />)}
    </div>
  );
}

export function Field({ label, help, children }: { label: ReactNode; help?: ReactNode; children: ReactNode }) {
  return (
    <div className="field">
      <label>{label}</label>
      {children}
      {help && <div className="help">{help}</div>}
    </div>
  );
}

export function Switch({
  on,
  onChange,
  label,
  disabled,
  title,
}: {
  on: boolean;
  onChange: (next: boolean) => void;
  label?: string;
  disabled?: boolean;
  title?: string;
}) {
  return (
    <button type="button" className={`switch ${on ? "on" : ""}`} role="switch" aria-checked={on} aria-label={label} title={title} disabled={disabled} onClick={() => onChange(!on)}>
      <span className="knob" />
    </button>
  );
}

export function Segmented<T extends string | number>({ value, options, onChange }: { value: T; options: { value: T; label: string; title?: string }[]; onChange: (next: T) => void }) {
  const id = useId();
  return (
    <div className="segmented" role="tablist">
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button key={option.value} type="button" role="tab" aria-selected={active} title={option.title} className={active ? "active" : ""} onClick={() => onChange(option.value)}>
            {active && <motion.span className="seg-ind" layoutId={id} transition={SPRING} />}
            <span className="seg-label">{option.label}</span>
          </button>
        );
      })}
    </div>
  );
}

export function Tabs<T extends string>({ value, options, onChange }: { value: T; options: { value: T; label: string; count?: number }[]; onChange: (next: T) => void }) {
  const id = useId();
  return (
    <div className="tabs" role="tablist">
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button key={option.value} type="button" role="tab" aria-selected={active} className={`tab ${active ? "active" : ""}`} onClick={() => onChange(option.value)}>
            <span>
              {option.label}
              {option.count !== undefined && <span className="muted"> {option.count}</span>}
            </span>
            {active && <motion.span className="tab-ind" layoutId={id} transition={SPRING} />}
          </button>
        );
      })}
    </div>
  );
}

/** Free-text tag input: type and press Enter to add, click × to remove. */
export function TagsInput({ values, onChange, placeholder }: { values: string[]; onChange: (next: string[]) => void; placeholder?: string }) {
  const add = (raw: string) => {
    const value = raw.trim();
    if (value && !values.includes(value)) onChange([...values, value]);
  };
  return (
    <div className="tags">
      {values.map((value) => (
        <span key={value} className="chip static">
          {value}
          <span
            className="remove"
            role="button"
            onClick={() => onChange(values.filter((entry) => entry !== value))}
          >
            ×
          </span>
        </span>
      ))}
      <input
        placeholder={placeholder ?? "输入后按回车添加"}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === ",") {
            event.preventDefault();
            add(event.currentTarget.value);
            event.currentTarget.value = "";
          } else if (event.key === "Backspace" && !event.currentTarget.value && values.length) {
            onChange(values.slice(0, -1));
          }
        }}
      />
    </div>
  );
}

export function Toasts() {
  const { toasts, dismissToast } = useApp();
  return (
    <div className="toast-stack" aria-live="polite">
      <AnimatePresence initial={false}>
        {toasts.map((toast) => (
          <motion.div
            key={toast.id}
            layout
            className={`toast ${toast.kind}`}
            onClick={() => dismissToast(toast.id)}
            role="status"
            initial={{ opacity: 0, y: 28, filter: "blur(8px)" }}
            animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
            exit={{ opacity: 0, y: 10, scale: 0.96 }}
            transition={{ type: "spring", stiffness: 440, damping: 32 }}
          >
            <i className="toast-bar" />
            {toast.message}
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const tone = status === "completed" || status === "read" ? "live" : status === "failed" ? "danger" : status === "running" || status === "queued" ? "opinion" : "";
  return <Badge tone={tone}>{statusLabel(status)}</Badge>;
}

export function statusLabel(status: string): string {
  return labels.status[status] ?? status;
}
