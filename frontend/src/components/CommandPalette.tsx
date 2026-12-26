import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { useLockScroll } from "../motion/useGlare";
import { switchTheme } from "../motion/theme";
import { SPRING } from "../motion/tokens";
import { NAV } from "../nav";
import { navigate } from "../router";
import { useApp } from "../store";
import { Icon } from "./ui";

interface Command {
  id: string;
  group: string;
  label: string;
  hint: string;
  icon: string;
  key?: string;
  keywords?: string;
  run: () => void;
}

/** 0 = no match; 3 = starts with the query, 2 = contains it, 1 = the query's letters appear in order. */
function score(query: string, text: string): number {
  const haystack = text.toLowerCase();
  const at = haystack.indexOf(query);
  if (at === 0) return 3;
  if (at > 0) return 2;
  let cursor = 0;
  for (const ch of haystack) if (ch === query[cursor]) cursor++;
  return cursor === query.length ? 1 : 0;
}

function highlight(text: string, query: string): ReactNode {
  if (!query) return text;
  const at = text.toLowerCase().indexOf(query);
  if (at < 0) return text;
  return (
    <>
      {text.slice(0, at)}
      <mark>{text.slice(at, at + query.length)}</mark>
      {text.slice(at + query.length)}
    </>
  );
}

/** ⌘K. Modules first, then the few things worth doing from anywhere. Arrow keys move, Enter runs. */
export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { status, theme, setTheme } = useApp();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  useLockScroll(open);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActive(0);
    const timer = window.setTimeout(() => input.current?.focus(), 40);
    return () => window.clearTimeout(timer);
  }, [open]);

  const commands = useMemo<Command[]>(() => {
    const modules: Command[] = NAV.map((entry, index) => ({
      id: entry.path,
      group: "模块",
      label: entry.label,
      hint: entry.hint,
      icon: entry.icon,
      key: String(index + 1),
      keywords: entry.en,
      run: () => navigate(entry.path),
    }));
    const actions: Command[] = [
      { id: "research", group: "操作", label: "发起深度研究", hint: "写下一个想弄清楚的问题", icon: "research", keywords: "research 报告", run: () => navigate("/research") },
      {
        id: "slides",
        group: "操作",
        label: "做一页幻灯片",
        hint: "一问一页，导出可改的 PPT",
        icon: "slides",
        keywords: "slides ppt 模板 演示 deck",
        run: () => navigate("/slides"),
      },
      {
        id: "theme",
        group: "操作",
        label: theme === "dark" ? "切换到浅色主题" : "切换到深色主题",
        hint: theme === "dark" ? "雪原" : "峡湾夜",
        icon: theme === "dark" ? "sun" : "moon",
        keywords: "theme 亮 暗 light dark",
        run: () => switchTheme(() => setTheme(theme === "dark" ? "light" : "dark")),
      },
    ];
    if (status?.demo_mode) {
      actions.push({ id: "key", group: "操作", label: "配置模型 API Key", hint: "演示模式下的分析没有经过模型判断", icon: "bolt", keywords: "glm llm key 模型", run: () => navigate("/preferences") });
    }
    return [...modules, ...actions];
  }, [status, theme, setTheme]);

  const results = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands;
    return commands
      .map((command) => ({ command, rank: Math.max(score(q, command.label), score(q, command.hint) * 0.8, score(q, command.keywords ?? "") * 0.7) }))
      .filter((row) => row.rank > 0)
      .sort((a, b) => b.rank - a.rank)
      .map((row) => row.command);
  }, [commands, query]);

  useEffect(() => {
    setActive((index) => Math.min(index, Math.max(0, results.length - 1)));
  }, [results]);

  useEffect(() => {
    list.current?.querySelector('[data-active="true"]')?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const choose = (command: Command) => {
    onClose();
    command.run();
  };

  return (
    <AnimatePresence>
      {open && (
        <div className="overlay palette-root">
          <motion.div className="scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }} onClick={onClose} />
          <motion.div
            className="palette"
            role="dialog"
            aria-modal="true"
            aria-label="命令面板"
            initial={{ opacity: 0, y: 18, scale: 0.97, filter: "blur(10px)" }}
            animate={{ opacity: 1, y: 0, scale: 1, filter: "blur(0px)" }}
            exit={{ opacity: 0, y: 10, scale: 0.98, filter: "blur(6px)" }}
            transition={SPRING.sheet}
          >
            <div className="palette-input">
              <Icon name="search" />
              <input
                ref={input}
                value={query}
                placeholder="去哪里？输入模块或操作…"
                aria-label="搜索模块或操作"
                onChange={(event) => {
                  setQuery(event.target.value);
                  setActive(0);
                }}
                onKeyDown={(event) => {
                  if (event.nativeEvent.isComposing) return;
                  if (event.key === "ArrowDown") {
                    event.preventDefault();
                    setActive((index) => Math.min(index + 1, Math.max(0, results.length - 1)));
                  } else if (event.key === "ArrowUp") {
                    event.preventDefault();
                    setActive((index) => Math.max(index - 1, 0));
                  } else if (event.key === "Enter") {
                    event.preventDefault();
                    const command = results[active];
                    if (command) choose(command);
                  } else if (event.key === "Escape") {
                    event.preventDefault();
                    onClose();
                  }
                }}
              />
              <kbd className="mono">Esc</kbd>
            </div>
            <div className="palette-list" ref={list} role="listbox">
              {results.map((command, index) => {
                const selected = index === active;
                const heading = index === 0 || results[index - 1].group !== command.group ? command.group : null;
                return (
                  <div key={command.id}>
                    {heading && <div className="palette-group mono">{heading}</div>}
                    <button
                      type="button"
                      role="option"
                      aria-selected={selected}
                      data-active={selected ? "true" : undefined}
                      className="pal-item"
                      style={{ "--i": index } as CSSProperties}
                      onClick={() => choose(command)}
                      onMouseMove={() => active !== index && setActive(index)}
                    >
                      {selected && <motion.span className="pal-cursor" layoutId="pal-cursor" transition={SPRING.glide} />}
                      <span className="pal-idx mono">{command.key ?? "↵"}</span>
                      <Icon name={command.icon} />
                      <span className="pal-label">{highlight(command.label, query.trim())}</span>
                      <span className="pal-hint">{highlight(command.hint, query.trim())}</span>
                    </button>
                  </div>
                );
              })}
              {results.length === 0 && (
                <div className="palette-empty">
                  没有「{query}」对应的结果
                </div>
              )}
            </div>
            <div className="palette-foot mono">
              <span>↑↓ 选择</span>
              <span>↵ 打开</span>
              <span>1–9 直达模块</span>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
