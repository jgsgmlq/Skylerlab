// endpoints/studio.js — 成果域的接口怎么改写成页面的形状：演示、成稿、回顾。接口在 studio/router.py。

// 一套演示：每一页的问题、要求，和页面上画的（标题、要点、图、表）。图是 /slides/decks/{id}/assets/{file} 的 png
export function deck(d) {
  return {
    id: d.id,
    title: d.title,
    template_name: d.template_name,
    ratio: d.ratio,
    count: d.count,
    created_at: d.created_at,
    size: d.size || null,
    theme: d.theme || null,
    pages: (d.slides || []).map((s) => {
      const sp = s.spec || {};
      return {
        id: s.id,
        q: s.question || '',
        req: s.instruction || '',
        label: sp.label || '',
        spec: sp,
        status: s.status,
        err: s.error || '',
        sources: s.sources || [],
        run_id: s.run_id || null,
      };
    }),
  }; // run_id：这一页是哪一次任务做的，失败了舞台上有它才能重做
}

// 一套演示在名单里的那一行
export const deckRow = (d) => ({
  id: d.id,
  title: d.title,
  template_name: d.template_name,
  ratio: d.ratio,
  count: d.count,
  pages: d.pages,
  done: d.done,
  created_at: d.created_at,
  updated_at: d.updated_at,
});

// 成稿：名单里带的节标题（搜索面板要索引）。正文和引用表打开时才读，见 docText
export function docIndex(d) {
  return {
    id: d.id,
    title: d.title,
    url: d.url,
    edition: d.edition,
    dated_at: d.dated_at,
    imported_at: d.imported_at,
    chars: d.chars,
    loaded: false,
    sections: (d.sections || []).map((s) => ({
      id: s.id,
      no: s.number || '',
      t: s.title || '',
      lv: s.level || 1,
      x: null,
      pts: null,
      cards: null,
    })),
    refs: null,
  };
}

// 成稿的正文（/kb/docs/{id}/text）：每一节的文字、导入时读出的知识点数和落在几张卡上、引用表。字段和原型的 docs-text.js 一样。
// 抓取时带进来的文档标题行（没有节号、正文以 <title> 开头）不算一节
export function docText(d) {
  return {
    id: d.id,
    title: d.title,
    url: d.url,
    edition: d.edition,
    dated_at: d.dated_at,
    imported_at: d.imported_at,
    chars: d.chars,
    loaded: true,
    sections: (d.sections || [])
      .filter((s) => !(!s.number && (s.text || '').trim().startsWith('<title>')))
      .map((s) => ({
        id: s.id,
        no: s.number || '',
        t: s.title || '',
        lv: s.level || 1,
        x: s.text || '',
        pts: s.points || 0,
        cards: s.cards || 0,
      })),
    refs: (d.refs || []).map((r) => ({ n: r.n, t: r.title, u: r.url, note: r.note, item: r.item_id })),
  };
}
