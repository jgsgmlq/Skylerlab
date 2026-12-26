/** The modules, in the order they appear everywhere: the command palette, hotkeys, the dock. */
export interface NavEntry {
  path: string;
  label: string;
  en: string;
  icon: string;
  hint: string;
}

export const NAV: NavEntry[] = [
  { path: "/", label: "概览", en: "Overview", icon: "dashboard", hint: "值得关注的动态" },
  { path: "/radar", label: "热点雷达", en: "Radar", icon: "radar", hint: "每日简报" },
  { path: "/agent", label: "Agent 研究雷达", en: "Agent Radar", icon: "agents", hint: "技术问题跟踪" },
  { path: "/research", label: "深度研究", en: "Research", icon: "research", hint: "研究报告" },
  { path: "/slides", label: "幻灯片", en: "Slides", icon: "slides", hint: "一问一页，导出可改的 PPT" },
  { path: "/tutor", label: "技术讲解", en: "Tutor", icon: "tutor", hint: "读懂一篇资料" },
  { path: "/library", label: "知识库", en: "Library", icon: "library", hint: "条目、分类与笔记" },
  { path: "/kb", label: "知识树", en: "Knowledge", icon: "tree", hint: "概念卡与实践案例" },
  { path: "/preferences", label: "偏好设置", en: "Preferences", icon: "settings", hint: "方向、信息源与模型" },
];
