// endpoints/me.js — 「我的」域和底座的接口怎么改写成页面的形状：偏好、用量、备份。接口在 me/router.py、api/data.py。

// 偏好设置：接口的 preferences 去掉 seeded_feeds，带上最后一次保存的时间
export const prefs = (r) => {
  const p = Object.assign({}, r.preferences || {});
  delete p.seeded_feeds;
  p._updated_at = r.updated_at || null;
  return p;
};

// 某一天、某一类、某个模型用了几次、多少 token：用量页画的那一行
export const usageCall = (c) => [c.day, c.kind, c.model, c.count, c.tokens];

// 一个备份文件
export const backup = (b) => ({
  name: b.name,
  mb: b.mb,
  at: String(b.at || '')
    .slice(0, 16)
    .replace('T', ' '),
});
