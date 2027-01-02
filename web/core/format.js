// core/format.js — 几个格式化的小函数，接口模块和页面都用。

const pad = (n) => String(n).padStart(2, '0');

// 接口的 UTC 时间串 → 本地时间串「YYYY-MM-DD HH:MM:SS」（和原型里 runs、feeds 的写法一样），读的人看到的是自己钟上的数
export const local = (iso) => {
  if (!iso) return '';
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ''
    : `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
};

// 引用编号去掉：标题末尾的 [3] 之类
export const strip = (s) =>
  String(s || '')
    .replace(/\[\d+\]/g, '')
    .trim();
