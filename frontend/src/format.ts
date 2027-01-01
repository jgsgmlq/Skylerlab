const SOURCE_LABEL: Record<string, string> = {
  paper: "论文",
  repo: "开源项目",
  model: "模型",
  blog: "博客",
  news: "新闻",
  community: "社区",
  web: "网页",
};

const KIND_LABEL: Record<string, string> = {
  model_release: "模型发布",
  product: "产品",
  paper: "论文",
  repo: "项目",
  model: "模型",
  engineering_practice: "工程实践",
  benchmark: "评测",
  opinion: "观点",
  business: "商业",
  other: "其他",
};

const NATURE_LABEL: Record<string, string> = {
  official: "官方信息",
  research: "研究",
  engineering: "工程实践",
  opinion: "观点",
  community: "社区讨论",
  marketing_mixed: "含营销成分",
};

const FLAG_LABEL: Record<string, string> = {
  marketing_claim: "含营销说法",
  rumor: "传闻",
  unverified_benchmark: "评测数据未验证",
  snippet_only: "仅基于摘要",
};

const STATUS_LABEL: Record<string, string> = {
  queued: "排队中",
  running: "进行中",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
  inbox: "待读",
  reading: "在读",
  read: "已读",
  ignored: "已忽略",
};

const TIME_RANGE_LABEL: Record<string, string> = {
  day: "最近 24 小时",
  week: "最近一周",
  month: "最近一个月",
  year: "最近一年",
  "": "不限时间",
};

const DEPTH_LABEL: Record<string, string> = { quick: "快速", standard: "标准", deep: "深入" };

export const labels = { source: SOURCE_LABEL, kind: KIND_LABEL, nature: NATURE_LABEL, flag: FLAG_LABEL, status: STATUS_LABEL, timeRange: TIME_RANGE_LABEL, depth: DEPTH_LABEL };

export function fmtDate(value: string | null | undefined, withTime = false): string {
  if (!value) return "时间未知";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "时间未知";
  const pad = (n: number) => String(n).padStart(2, "0");
  const base = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  return withTime ? `${base} ${pad(date.getHours())}:${pad(date.getMinutes())}` : base;
}

/** A date as a masthead writes it, in the reader's own zone: 2026 年 12 月 26 日 · 周六. */
export function fmtDateLong(value: string | null | undefined): string {
  if (!value) return "时间未知";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "时间未知";
  const day = "日一二三四五六"[date.getDay()];
  return `${date.getFullYear()} 年 ${date.getMonth() + 1} 月 ${date.getDate()} 日 · 周${day}`;
}

/** A time of day in the reader's own zone, "06:30". */
export function fmtClock(value: string | null | undefined): string {
  if (!value) return "时间未知";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "时间未知";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function relative(value: string | null | undefined): string {
  if (!value) return "";
  const diff = Date.now() - new Date(value).getTime();
  if (Number.isNaN(diff)) return "";
  const minutes = Math.round(diff / 60000);
  if (minutes < 1) return "刚刚";
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days} 天前`;
  const months = Math.round(days / 30);
  return months < 12 ? `${months} 个月前` : `${Math.round(months / 12)} 年前`;
}

export function fmtNumber(value: number | null | undefined): string {
  if (value === null || value === undefined) return "";
  if (value >= 10000) return `${(value / 1000).toFixed(value >= 100000 ? 0 : 1)}k`;
  return String(value);
}

interface TokenUse {
  total_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
}

/** `12.3k tokens` for a task that used some, and nothing for one that used none (demo mode, or it ended before a call returned). */
export function fmtTokens(use: TokenUse | null | undefined): string {
  return use?.total_tokens ? `${fmtNumber(use.total_tokens)} tokens` : "";
}

/** The same total split into what went in and what came out, for a tooltip. */
export function tokenBreakdown(use: TokenUse): string {
  return `输入 ${use.prompt_tokens.toLocaleString("en-US")} · 输出 ${use.completion_tokens.toLocaleString("en-US")} tokens`;
}

export function host(url: string | null | undefined): string {
  try {
    return new URL(url || "").hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

export function truncate(text: string | null | undefined, limit: number): string {
  const value = text || "";
  return value.length > limit ? `${value.slice(0, limit - 1).trimEnd()}…` : value;
}

export function download(filename: string, content: string, type = "text/markdown;charset=utf-8"): void {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}
