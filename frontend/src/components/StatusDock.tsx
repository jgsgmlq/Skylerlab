import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { finePointer } from "../lib/gsap";
import { switchTheme } from "../motion/theme";
import { EASE } from "../motion/tokens";
import { useApp } from "../store";
import type { ActiveRun } from "../types";
import { Icon } from "./ui";

type State = "ok" | "connecting" | "error";

const STATE_LABEL: Record<State, string> = { ok: "在线", connecting: "连接中", error: "离线" };

/** What a run is called on the page that follows it. */
const TASK_LABEL = { radar: "扫描", dig: "深挖", research: "研究", slide: "幻灯片" } as const;

function taskLabel(run: ActiveRun): string {
  if (run.type === "research") return TASK_LABEL.research;
  if (run.type === "slide") return TASK_LABEL.slide;
  return run.scope === "agent" ? TASK_LABEL.dig : TASK_LABEL.radar;
}

function taskHref(run: ActiveRun): string {
  if (run.type === "research") return `#/research?run=${run.id}`;
  if (run.type === "slide") return `#/slides?run=${run.id}`;
  return run.scope === "agent" ? `#/radar?scope=agent&run=${run.id}` : `#/radar?run=${run.id}`;
}

/** How long a task has been waited for: from its start while it runs, from the request while it queues. */
function elapsed(run: ActiveRun, now: number): string {
  const from = new Date(run.started_at ?? run.created_at).getTime();
  if (Number.isNaN(from)) return "";
  const seconds = Math.max(0, Math.floor((now - from) / 1000));
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m${String(seconds % 60).padStart(2, "0")}s`;
  return `${Math.floor(minutes / 60)}h${String(minutes % 60).padStart(2, "0")}m`;
}

/** The current time, advanced every second while wanted, so the elapsed time of a task stays true. */
function useClock(ticking: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!ticking) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [ticking]);
  return now;
}

/**
 * The small instrument in the bottom right corner. It is one line until hovered (or tapped), so it never
 * covers the page; opened up, every row is a link to where that status is dealt with.
 */
export function StatusDock() {
  const { status, statusError, theme, setTheme } = useApp();
  const [open, setOpen] = useState(false);
  const state: State = statusError ? "error" : !status ? "connecting" : "ok";
  const demo = status?.demo_mode ?? false;
  const providers = status?.search.filter((provider) => provider.configured) ?? [];
  const tasks = status?.active_runs ?? [];
  const pending = status?.counts.pending_analysis ?? 0;
  const now = useClock(open && tasks.length > 0);
  // While tasks run the line speaks about them; the model and the sources have their own rows below.
  const summary = statusError
    ? "后端未连接"
    : !status
      ? "正在连接…"
      : tasks.length > 0
        ? [`${tasks.length} 个任务进行中`, demo && "演示模式", pending > 0 && `${pending} 条待分析`].filter(Boolean).join(" · ")
        : [demo ? "演示模式" : `模型 ${status.llm.model}`, `${providers.length} 个信息源`, pending > 0 && `${pending} 条待分析`]
            .filter(Boolean)
            .join(" · ");

  return (
    <motion.aside
      className={`dock ${open ? "open" : ""}`}
      aria-label="系统状态"
      onMouseEnter={() => finePointer() && setOpen(true)}
      onMouseLeave={() => finePointer() && setOpen(false)}
      initial={{ opacity: 0, y: 18 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 1.4, duration: 0.8, ease: EASE }}
    >
      <div className="dock-bar">
        <Pulse state={state} />
        <button type="button" className="dock-toggle" aria-expanded={open} aria-label={open ? "收起系统状态" : "展开系统状态"} onClick={() => setOpen((value) => !value)}>
          <span className="dock-state mono">{STATE_LABEL[state]}</span>
          <span className={`dock-summary mono ${statusError ? "danger" : demo ? "warn" : !status ? "" : "live"}`}>{summary}</span>
        </button>
        <button
          type="button"
          className="dock-btn"
          onClick={(event) => {
            // the new theme opens from the middle of the switch, also when it is pressed from the keyboard
            const rect = event.currentTarget.getBoundingClientRect();
            switchTheme(() => setTheme(theme === "dark" ? "light" : "dark"), { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 });
          }} aria-label={theme === "dark" ? "切换到浅色主题" : "切换到深色主题"} title={theme === "dark" ? "浅色主题" : "深色主题"}>
          <Icon name={theme === "dark" ? "sun" : "moon"} />
        </button>
      </div>
      <div className="dock-more">
        <div>
          <div className="dock-rows">
            {statusError ? (
              <a className="dock-row danger" href="#/preferences" title={statusError}>
                <i className="dot" />
                后端未连接：{statusError}
              </a>
            ) : (
              status && (
                <>
                  <a className={`dock-row ${demo ? "warn" : "live"}`} href="#/preferences" title={demo ? "未配置模型 API Key，分析、简报和报告未经过模型判断" : (status.llm.base_url ?? undefined)}>
                    <i className="dot" />
                    {demo ? "演示模式 · 未配置模型" : `模型 ${status.llm.model}`}
                  </a>
                  <a className="dock-row" href="#/preferences" title={providers.map((provider) => provider.label).join("、")}>
                    <i className="dot" />
                    信息源 {providers.length} 个{status.groups.web?.length ? "" : " · 未配置网页搜索"}
                  </a>
                  {tasks.length === 0 ? (
                    <span className="dock-row dock-idle">
                      <i className="dot" />
                      没有进行中的任务
                    </span>
                  ) : (
                    tasks.map((task) => (
                      <a key={task.id} className={`dock-row dock-task ${task.status === "running" ? "live" : ""}`} href={taskHref(task)} title={task.question}>
                        <i className="dot" />
                        <span className="dock-task-main">
                          <span className="dock-task-top">
                            <span className="dock-task-kind">{taskLabel(task)}</span>
                            <span className="dock-task-q">{task.question}</span>
                            <span className="dock-task-time mono">
                              {task.status === "running" ? "运行中" : "排队中"} {elapsed(task, now)}
                            </span>
                          </span>
                          <span className="dock-task-step">{task.last_event?.message ?? (task.status === "running" ? "正在启动" : "等待空闲的运行名额")}</span>
                        </span>
                      </a>
                    ))
                  )}
                  {pending > 0 && (
                    <a className="dock-row" href="#/library?pending=1" title="尚未分析的条目">
                      <i className="dot" />
                      {pending} 条待分析
                    </a>
                  )}
                </>
              )
            )}
          </div>
          <div className="dock-foot mono">
            <span title="今天的日期，供判断信息的时效">{status?.app.today ?? ""}</span>
            <span>v{status?.app.version ?? "…"}</span>
          </div>
        </div>
      </div>
    </motion.aside>
  );
}

function Pulse({ state }: { state: State }) {
  return (
    <svg className={`pulse ${state}`} viewBox="0 0 20 20" aria-hidden="true">
      <circle className="pulse-ring" cx="10" cy="10" r="8" />
      <circle className="pulse-core" cx="10" cy="10" r="3" />
    </svg>
  );
}
