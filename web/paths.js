// paths.js — 主路径上会调模型的几处，都先给一张确认底片，点了「开始」才排队：研究一次（快速研究、深入了解）、课题上的任务（深挖一期、写一份报告、更新研究现状）。
// 跟一跟不调模型，把线索建成一个课题，也先说清楚会发生什么。接在 studio.js 之后（估花多少要读真实的运行记录）、common.js 之前。
// 任务开始以后交给 common.js 的 followRun 跟进度。沉淀一句到知识树还没接上后台：被叫到时只说一句，不写卡。
(function () {
  const H = window.HUB;
  if (!H || !H.topics || !H.studio || !H.library) return;
  const { $, esc, D, S, toast, fmtMD, short } = H;
  const C = window.HUB_COMMON || { runs: [] };
  const API = H.API,
    LZ = () => H.LZ || H.L;
  const P = { sunk: [], cards: new Map() }; // 沉淀的句子、沉淀时新建的卡：现在都是空的，别的模块读它
  const NOTE = 'font-size:12.5px;color:var(--ink-3)'; // 底片里的小字说明，和别的底片一个写法
  const fail = (e) => (e && e.message) || String(e);

  // ── 上几次花了多少 ──────────────────────────
  // 同一种的最近 5 次完成的运行：平均多少 token、多少分钟。没记 token 的不算进平均，写明有几次
  const wan = (n) => `${(n / 1e4).toFixed(1)} 万`;
  const mean = (a) => a.reduce((x, y) => x + y, 0) / a.length;
  const byStarted = (a, b) => String(b.started || '').localeCompare(String(a.started || ''));
  function costOf(list, kind) {
    const last = list.filter((r) => r.status === 'completed').slice(0, 5);
    if (!last.length) return `还没有跑过${kind}，没有可参考的数。`;
    const toks = last.filter((r) => r.tt > 0),
      base = toks.length ? toks : last; // 用时跟着算 token 的那几次；都没记 token 就看全部
    const mins = base
      .filter((r) => r.started && r.finished)
      .map((r) => (new Date(r.finished) - new Date(r.started)) / 6e4)
      .filter((m) => m > 0);
    const time = mins.length ? `，${mins.length > 1 ? '平均 ' : ''}${Math.round(mean(mins))} 分钟` : '';
    if (!toks.length) return `最近 ${last.length} 次${kind}没记 token，没有可参考的数${time}。`;
    return `最近 ${toks.length} 次${kind}${toks.length > 1 ? '平均' : '用了'} ${wan(mean(toks.map((r) => r.tt)))} token${time}。`;
  }

  // ── 确认底片 ────────────────────────────────
  // cur 是现在开着的那张确认底片。重画只动它：人已经关了底片、或走到了别的底片上，就不动
  let cur = null;
  const mine = (st) => cur === st && !!$('#sheet-body [data-confirm]');
  const paint = (st, html) => {
    if (mine(st)) H.rerenderSheet(html);
  };
  const errHTML = (err) => `<p class="boot mono err c-err">没开始：${esc(err)}。</p>`; // 底片是深色的，这一行用纸色（c2.css）
  const busyHTML = (st, go, act) =>
    `<div class="acts"><button class="btn acc" ${act}${st.busy ? ' disabled' : ''}>${st.busy ? '正在排队…' : go}</button><button class="btn ghost" data-back="1"${st.busy ? ' disabled' : ''}>先不</button></div>${st.err ? errHTML(st.err) : ''}`;

  // ── 研究一次 ────────────────────────────────
  // 快速研究的表单、探索里的「深入了解」、搜索面板都走这里。底片上写清楚问什么、多深、上几次花了多少，深度能改。
  // o：{ q 问题, depth 深度（默认快速）, why 一句来路, lead 线索的编号（有就走 /leads/{id}/research，线索记成已研究）, from 点的那个控件, back 回去的那一句, after 开始了以后要做的事 }
  const DEPTH = { quick: '快速研究', standard: '标准研究', deep: '深入研究' };
  const researchCost = (depth) =>
    costOf(C.runs.filter((r) => r.type === 'research' && r.depth === depth).sort(byStarted), DEPTH[depth]);
  function researchHTML(st) {
    return `<div class="k"><span>${DEPTH[st.depth]}</span><span class="en">research</span><span>点了开始才调模型</span></div>
      <h2>${esc(st.q)}</h2>${st.why ? `<p class="mono" style="${NOTE}">${esc(st.why)}</p>` : ''}
      <h4>多深</h4><div class="facets" data-confirm="research">${Object.keys(DEPTH)
        .map(
          (k) =>
            `<button data-rd-pick="${k}" class="${k === st.depth ? 'cur' : ''}" aria-pressed="${k === st.depth}">${DEPTH[k]}${k === 'quick' ? ' · 几分钟' : ''}</button>`
        )
        .join('')}</div>
      <p>${researchCost(st.depth)}</p>${busyHTML(st, '开始', 'data-rd-go="1"')}`;
  }
  // 没给 from（不是从某个控件点出来的）也写清楚回到哪：按现在所在的空间
  const BACK_LABEL = {
    topics: '回到课题列表',
    explore: '回到探索',
    lib: '回到资料库',
    studio: '回到成果',
    stroll: '回到漫步',
  };
  function startResearch(o) {
    const q = String(o.q || '').trim();
    if (!q) return;
    if (q.length < 4 || q.length > 1000) {
      toast(q.length < 4 ? '问题太短，至少写 4 个字。' : '问题太长，最多 1000 个字。');
      return;
    }
    const st = (cur = {
      q,
      depth: DEPTH[o.depth] ? o.depth : 'quick',
      why: o.why || '',
      lead: o.lead || '',
      after: o.after || null,
      busy: false,
      err: '',
    });
    const label = o.back || BACK_LABEL[S.view] || '回到简报',
      origin = o.from ? H.originFrom(o.from, label) : { label, el: null, scrollY: window.scrollY, view: S.view };
    H.openSheet(researchHTML(st), { kind: 'card', id: 'research', label: DEPTH[st.depth] }, origin);
  }
  async function goResearch() {
    const st = cur;
    if (!st || st.busy) return;
    st.busy = true;
    paint(st, researchHTML(st));
    try {
      const r = st.lead
        ? await API.send('POST', `/leads/${st.lead}/research`, { depth: st.depth })
        : await API.send('POST', '/research', { question: st.q, depth: st.depth });
      const run = st.lead ? r && r.run : r;
      if (!run || !run.id) throw new Error('接口没有给任务的编号');
      if (st.lead && r.lead) {
        const l = D.leads.find((x) => x.id === st.lead);
        if (l) Object.assign(l, r.lead);
      }
      const after = st.after;
      H.closeSheet();
      cur = null;
      if (after) after();
      if (H.explore && H.explore.rerender && /^#\/exp/.test(location.hash)) H.explore.rerender();
      follow(run.id);
    } catch (e) {
      st.busy = false;
      st.err = fail(e);
      if (mine(st)) paint(st, researchHTML(st));
      else toast(`没开始：${st.err}`);
    }
  }
  // 任务排上队了：去向一行带上任务面板的链接，面板跟着这一次看。followRun 还没接上时，自己先重读一遍任务名单让这一次出现在面板里，再隔两秒看一眼，结束了再读一遍
  function follow(id) {
    const common = H.common;
    done('开始了。', '#tasks', '去任务面板看进度 →');
    if (common && typeof common.followRun === 'function') {
      common.followRun(id);
      return;
    }
    const refresh = () =>
      LZ()
        .refreshRuns()
        .then(() => {
          if (common && common.show && !$('#tasks').hidden) common.show('#tasks');
        })
        .catch(() => {});
    if (common && common.show) common.show('#tasks');
    refresh();
    let n = 0;
    const tick = () =>
      API.get('/runs/' + id)
        .then((r) =>
          (r.status === 'queued' || r.status === 'running') && n++ < 150
            ? new Promise((res) => setTimeout(res, 2000)).then(tick)
            : refresh()
        )
        .catch(() => {});
    setTimeout(tick, 3000);
  }

  // ── 课题上的任务：深挖一期、写一份报告、更新研究现状 ──
  // 都调模型。底片上写跑什么、上几次花了多少（/research-topics/{id}/estimate：先看这个课题自己跑过的，没有就看所有课题的）；
  // 深挖和报告写完接口会自己再写一版研究现状，底片上也写它大约花多少。报告能选多深。
  // o：{ kind: dig | report | synthesize, topic 接口给的那一份, from 点的那个控件, back 回去的那一句, after 底片关了又没开始时要做的事, onStart 开始了以后要做的事 }
  const KIND = {
    dig: {
      label: '深挖一期',
      en: 'dig once',
      cost: '深挖',
      what: () => '对这个课题再扫一遍：范围最近一周，深入。跑完的结果在任务面板和课题页的历史里看。',
    },
    report: {
      label: '写一份报告',
      en: 'a report',
      cost: '研究',
      what: () => '对这个课题的问题研究一次，写一份报告。报告进成果，也挂在课题页的成果里。',
    },
    synthesize: {
      label: '更新研究现状',
      en: 'rewrite',
      cost: '研究现状',
      what: () => '从树上的证据重写一版研究现状：现在的说法、争议和没解决的问题。',
    },
  };
  const costLine = (e, kind) =>
    e && e.runs
      ? `最近 ${e.runs} 次${kind}平均 ${wan(e.tokens)} token${e.minutes ? `、${Math.round(e.minutes)} 分钟` : ''}。`
      : `还没有跑过${kind}，没有可参考的数。`;
  // 估计接口还带材料数（evidence：资料、知识点、实践案例各几条）。三样都是 0 时这个课题的研究现状写不了：
  // 底片写明原因，「开始」换成「去深挖一期」（当场换成深挖的底片）。接口自己也拦，所以没读到估计时点了开始也不会白调模型
  const NO_MATERIAL =
    '这个课题还没有可以依据的材料：没有跑过任务，也没有关联带知识点的卡片。先深挖一期，跑完会自动写第一版。';
  function jobHTML(st) {
    const k = KIND[st.kind],
      t = st.topic,
      e = st.est,
      syn = e && e.synthesis;
    const ev = e && e.evidence,
      empty = st.kind === 'synthesize' && !!ev && !(ev.sources + ev.statements + ev.cases);
    return `<div data-confirm="tjob"><div class="k"><span>${k.label}</span><span class="en">${k.en}</span><span>点了开始才调模型</span></div>
      <h2>${esc(t.question)}</h2>${t.why ? `<p class="mono" style="${NOTE}">${esc(short(t.why, 90))}</p>` : ''}
      <p>${k.what()}</p>
      ${
        st.kind === 'report'
          ? `<h4>多深</h4><div class="facets">${Object.keys(DEPTH)
              .map(
                (d) =>
                  `<button data-tj-pick="${d}" class="${d === st.depth ? 'cur' : ''}" aria-pressed="${d === st.depth}">${DEPTH[d]}</button>`
              )
              .join('')}</div>`
          : ''
      }
      ${empty ? '' : `<p>${st.estErr ? `上几次花了多少没读到：${esc(st.estErr)}。` : e ? costLine(e[st.kind], k.cost) : '正在读上几次花了多少…'}</p>`}
      ${st.kind !== 'synthesize' && e ? `<p>写完会自动更新研究现状，${syn ? `约 ${wan(syn.tokens)} token${syn.minutes ? `、${Math.round(syn.minutes)} 分钟` : ''}` : '研究现状还没有跑过，没有可参考的数'}。</p>` : ''}
      ${empty ? `<p>${NO_MATERIAL}</p><div class="acts"><button class="btn acc" data-tj-dig="1">去深挖一期 →</button><button class="btn ghost" data-back="1">先不</button></div>` : busyHTML(st, '开始', 'data-tj-go="1"')}</div>`;
  }
  function topicJob(o) {
    const k = KIND[o.kind];
    if (!k || !o.topic || !o.topic.id) return;
    const st = (cur = {
      job: true,
      kind: o.kind,
      topic: o.topic,
      depth: 'standard',
      est: null,
      estErr: '',
      busy: false,
      err: '',
      after: o.after || null,
      onStart: o.onStart || null,
    });
    const label = o.back || '回到课题';
    H.openSheet(
      jobHTML(st),
      { kind: 'card', id: `tjob:${o.kind}:${o.topic.id}`, label: k.label },
      o.from ? H.originFrom(o.from, label) : { label, el: null, scrollY: window.scrollY, view: S.view }
    );
    API.get(`/research-topics/${o.topic.id}/estimate`).then(
      (r) => {
        st.est = r || {};
        if (mine(st)) paint(st, jobHTML(st));
      },
      (e) => {
        st.estErr = fail(e);
        if (mine(st)) paint(st, jobHTML(st));
      }
    );
  }
  async function goJob() {
    const st = cur;
    if (!st || st.busy) return;
    st.busy = true;
    paint(st, jobHTML(st));
    try {
      const base = `/research-topics/${st.topic.id}`;
      const r =
        st.kind === 'dig'
          ? await API.send('POST', base + '/dig', { time_range: 'week', depth: 'deep' })
          : st.kind === 'report'
            ? await API.send('POST', base + '/report', { depth: st.depth })
            : await API.send('POST', base + '/synthesize');
      const run = r && r.run;
      if (!run || !run.id) throw new Error('接口没有给任务的编号');
      const onStart = st.onStart;
      H.closeSheet();
      cur = null;
      if (onStart) onStart(run);
      follow(run.id);
    } catch (e) {
      st.busy = false;
      st.err = fail(e);
      if (mine(st)) paint(st, jobHTML(st));
      else toast(`没开始：${st.err}`);
    }
  }

  // ── 跟一跟：线索 → 课题 ─────────────────────
  // 不调模型。先说清楚：建成的是一个空的课题，深挖一期才有研究现状。「建成课题」只建课题；建好人就在课题页上，深挖的确认底片开在那里（估花多少要课题先存在）
  function trackHTML(l, st) {
    return `<div class="k"><span>跟一跟</span><span class="en">lead to topic</span><span>一步确认</span></div><h2>${esc(l.title)}</h2><p class="why">${esc(l.reason)}</p>
      <p>跟一跟会建成一个课题。它是空的，先深挖一期才有研究现状。</p>${busyHTML(st, '建成课题', 'data-lead-go="1"')}`;
  }
  function followLead(id, el) {
    const l = D.leads.find((x) => x.id === id);
    if (!l) return;
    const st = (cur = { id, busy: false, err: '' });
    H.openSheet(
      trackHTML(l, st),
      { kind: 'card', id: 'lead', label: '跟一跟' },
      el ? H.originFrom(el, '回到探索') : null
    );
  }
  async function goTrack() {
    const st = cur;
    if (!st || st.busy) return;
    const l = D.leads.find((x) => x.id === st.id);
    if (!l) {
      H.closeSheet();
      cur = null;
      return;
    }
    st.busy = true;
    paint(st, trackHTML(l, st));
    try {
      const r = await API.send('POST', `/leads/${st.id}/track`, { dig: false });
      if (r.lead) Object.assign(l, r.lead);
      else Object.assign(l, { status: 'accepted', target_type: 'topic', target_id: r.topic_id });
      const topicId = r.topic_id || l.target_id;
      if (!topicId) throw new Error('接口没有给课题的编号');
      if (H.topics.read) H.topics.read().catch(() => null); // 名单里有了它，搜索面板、成果才认得
      H.closeSheet();
      cur = null;
      if (H.explore && H.explore.rerender && /^#\/exp/.test(location.hash)) H.explore.rerender();
      const name = short(l.title, 16),
        line = () =>
          done(
            `跟上了，课题「${name}」建好了。它是空的，先深挖一期才有研究现状。`,
            '#/topics/' + topicId,
            '在课题页看 →'
          );
      if (H.topics.show) H.topics.show(topicId, { job: { kind: 'dig', after: line } });
      else done(`跟上了，课题「${name}」建好了。`, '#/topics/' + topicId, '去课题页 →');
    } catch (e) {
      st.busy = false;
      st.err = fail(e);
      if (mine(st)) paint(st, trackHTML(l, st));
      else toast(`没跟成：${st.err}`);
    }
  }

  // ── 沉淀一句到知识树 ──────────────────────────
  // 这句话 → 证据落在哪 → 找一张卡（没有就新建）→ 选栏目 → POST /kb/points，写成「我确认的」知识点（origin=reader）。
  // 条目页、卡片页、对话的答案都能进来。卡页的栏目里和「我的」里看得到。机器写句子时不把它当成那篇文章说的
  const KINDS = [
    ['architecture', '架构卡', ['原理', '适用场景', '局限']],
    ['method', '方法卡', ['原理', '步骤', '优点', '局限']],
    ['tool', '工具卡', ['原理', '能做什么', '怎么接入', '开源还是收费', '局限']],
    ['benchmark', '基准卡', ['原理', '构成与指标', '当前成绩', '已知问题', '局限']],
  ];
  let st = null,
    seq = 0;
  // 浮着的面板（对话栏、任务面板）压在底片的按钮上：从它们开底片，先把面板收起，底片上的「回到…」再打开
  const hidePanel = (view) => {
    if (H.common && H.common.hide && (view === 'chat' || view === 'tasks')) H.common.hide(true);
  };
  const cardName = (id) =>
    (D.cards[id] || {}).name || (H.library.TREE.find((r) => r.n.id === id) || { n: {} }).n.name || id;
  const allCards = () => H.library.TREE.filter((r) => r.n.kind === 'card').map((r) => r.n);
  const branches = () =>
    H.library.TREE.filter((r) => r.n.kind === 'branch').map((r) => ({
      id: r.n.id,
      path: (r.path || []).concat(r.n.name).join(' › '),
    }));
  // 栏目按卡的种类给全（FACETS，后端同一张表），空的栏目也能往里写；详情没读到时种类先按方法卡
  const facetsOf = () => {
    const k = st.card === 'new' ? st.kind : (D.cards[st.card] || {}).card_kind || 'method';
    return (KINDS.find((x) => x[0] === k) || KINDS[1])[2];
  };
  // src：{ text, picks, evidence: { item_id, quote, label } | null, from: { label }, card?, parent?, origin?, back? }
  function sink(src, el) {
    st = {
      text: src.text || '',
      card: src.card || '',
      facet: '',
      q: '',
      kind: 'method',
      parent: src.parent || '',
      src,
      busy: false,
      err: '',
    };
    cur = st;
    hidePanel(src.origin && src.origin.view);
    H.openSheet(
      sheetHTML(),
      { kind: 'card', id: 'sink', label: '沉淀一句到知识树' },
      src.origin ||
        (el
          ? H.originFrom(el, src.back || '回去')
          : { label: src.back || '回去', el: null, scrollY: window.scrollY, view: S.view })
    );
    if (st.card && !D.cards[st.card])
      API.get('/kb/nodes/' + encodeURIComponent(st.card)).then(
        (c) => {
          if (c && c.id) {
            D.cards[c.id] = c;
            if (st && st.card === c.id && mine(st)) rerender();
          }
        },
        () => {}
      );
  }
  function sheetHTML() {
    const q = st.q.trim(),
      ql = q.toLowerCase(),
      isNew = st.card === 'new';
    const hits =
      q && !st.card
        ? allCards()
            .filter((n) => n.name.toLowerCase().includes(ql))
            .slice(0, 8)
        : [];
    const facets = facetsOf();
    if (!st.facet || !facets.includes(st.facet)) st.facet = facets[0];
    const picks = st.src.picks || [],
      ev = st.src.evidence,
      ready = !!(st.text.trim() && st.card && st.facet);
    const parents = branches();
    if (st.parent && !parents.some((b) => b.id === st.parent)) st.parent = '';
    return `<div data-confirm="sink">
      <div class="k"><span>沉淀一句到知识树</span><span class="en">from sentence to card</span><span>机器写的字不进树，证据落在原始资料上</span></div>
      <h4><span class="no mono">1</span>这句话</h4><textarea class="sinkq" id="sink-t" rows="3" placeholder="挑下面一句，或者自己写一句" aria-label="这句话">${esc(st.text)}</textarea>
      ${picks.length ? `<div class="hits">${picks.map((p, i) => `<button type="button" data-ps-pick="${i}" class="${st.text === p ? 'cur' : ''}">${esc(short(p, 56))}</button>`).join('')}</div>` : ''}
      <h4><span class="no mono">2</span>证据落在</h4><p class="rel" style="${NOTE}">${esc(ev ? ev.label : '没有文章。只有这句话。')}</p>
      <h4><span class="no mono">3</span>找一张卡</h4>${
        st.card && !isNew
          ? `<div class="picked mono">${esc(cardName(st.card))} <button type="button" class="linkish" data-ps-unpick="1">换一张</button></div>`
          : isNew
            ? `<div class="picked mono">新建一张叫「${esc(q)}」的卡 <button type="button" class="linkish" data-ps-unpick="1">改成找一张</button></div>
        <p class="mono slbl">种类</p><div class="facets mono">${KINDS.map(([k, l]) => `<button type="button" data-ps-kind="${k}" class="${k === st.kind ? 'cur' : ''}">${l}</button>`).join('')}</div>
        <p class="mono slbl">放在哪</p><select class="sinkq sel" id="sink-parent" aria-label="放在树的哪个位置下">${parents.map((b) => `<option value="${esc(b.id)}"${b.id === st.parent ? ' selected' : ''}>${esc(b.path)}</option>`).join('')}</select>`
            : `<input class="sinkq" id="sink-q" type="search" placeholder="按名字搜，没有就新建" value="${esc(st.q)}" aria-label="找一张卡" autocomplete="off">
      ${hits.length ? `<div class="hits">${hits.map((n) => `<button type="button" data-ps-card="${esc(n.id)}">${esc(n.name)}<i>${n.points || 0} 条</i></button>`).join('')}</div>` : q ? '<div class="picked mono">没有叫这个名字的卡。</div>' : ''}
      ${q ? '<button class="btn ghost" type="button" data-ps-new="1">就新建一张</button>' : ''}`
      }
      <p class="mono slbl">栏目</p><div class="facets mono">${facets.map((f) => `<button type="button" data-ps-facet="${esc(f)}" class="${f === st.facet ? 'cur' : ''}">${esc(f)}</button>`).join('')}</div>
      ${st.err ? `<p class="boot mono err c-err">没写进去：${esc(st.err)}。</p>` : ''}
      <div class="acts"><button class="btn acc" type="button" data-ps-go="1"${ready && !st.busy ? '' : ' disabled'}>${!st.text.trim() ? '先挑一句，或者写一句' : !st.card ? '先找一张卡' : st.busy ? '正在写…' : '写进去，标「我确认的」'}</button><button class="btn ghost" type="button" data-back="1"${st.busy ? ' disabled' : ''}>先不写</button></div></div>`;
  }
  function rerender() {
    if (!st || !mine(st)) return;
    if (document.activeElement && document.activeElement.id === 'sink-q') {
      st.q = document.activeElement.value;
    }
    paint(st, sheetHTML());
    const f = $('#sink-q');
    if (f && st.src.focusQ) {
      f.focus();
      f.setSelectionRange(f.value.length, f.value.length);
    }
  }
  // 写进去：接口回知识点和卡。卡页正开着就重画（详情缓存先丢掉），树上的条数加一，去向一行说到哪张卡
  function go() {
    const text = (st.text || '').trim();
    if (!text || !st.card) return;
    const isNew = st.card === 'new',
      parent = $('#sink-parent') ? $('#sink-parent').value : st.parent;
    const body = isNew
      ? { text, new_card: { parent_id: parent, card_kind: st.kind, name: st.q.trim() }, facet: st.facet }
      : { text, card_id: st.card, facet: st.facet };
    const ev = st.src.evidence;
    if (ev && ev.item_id) {
      body.item_id = ev.item_id;
      body.quote = ev.quote || (ev.pickIsQuote && (st.src.picks || []).includes(text) ? text : '');
    }
    st.busy = true;
    st.err = '';
    paint(st, sheetHTML());
    API.send('POST', '/kb/points', body).then(
      (r) => {
        st.busy = false;
        cur = null;
        H.closeSheet();
        const card = r.card || {},
          facet = st.facet,
          back = st.src.back,
          wasSame =
            decodeURIComponent(location.hash.slice('#/lib/card/'.length)) === card.id &&
            /^#\/lib\/card\//.test(location.hash);
        st = null;
        delete D.cards[card.id]; // 卡页重画时重新读详情，栏目里才有这一句
        const row = H.library.TREE.find((x) => x.n.id === card.id);
        if (row) row.n.points = (row.n.points || 0) + 1;
        if (wasSame && H.library.route) H.library.route();
        done(
          `写进了${wasSame ? '这张卡' : `「${short(card.name || '', 24)}」`}的「${facet}」，标「我确认的」。`,
          '#/lib/card/' + encodeURIComponent(card.id),
          '去那张卡 →',
          back ? ['#/lib/tree', back] : null
        );
      },
      (e) => {
        if (!st) return;
        st.busy = false;
        st.err = fail(e);
        paint(st, sheetHTML());
      }
    );
  }
  // 沉淀时新建的卡现在是真的卡，树上就有；卡页上读者自己的句子和其他知识点画在一起，带「我确认的」。这两个别的模块会叫，给空的
  const newCard = () => null;
  const renderNewCard = () => false;
  const cardHTML = () => '';
  // 「我的」里的沉淀的句子：按需读（GET /kb/points），读到了人还在这一页就填进去
  function mineHTML() {
    const host = 'mine-sunk-' + ++seq;
    API.get('/kb/points').then(
      (r) => {
        const el = document.getElementById(host);
        if (!el) return;
        const rows = (r && r.points) || [];
        el.innerHTML = rows.length
          ? `<ul class="mine wide">${rows.map((p) => `<li class="row"><a href="#/lib/card/${encodeURIComponent(p.card ? p.card.id : '')}"><span class="src mono">${esc(p.card ? p.card.name : '')}</span><span class="ti">${esc(p.text)}</span><span class="mks mono">${esc(facetName(p.facet))}${p.item ? ' · 证据：' + esc(short(p.item.title, 26)) : ''} · ${esc(fmtMD(p.created_at))}</span></a></li>`).join('')}</ul>`
          : '<p class="empty">还没有。在条目、卡片或对话的答案里点「沉淀一句」。</p>';
      },
      (e) => {
        const el = document.getElementById(host);
        if (el)
          el.innerHTML = `<p class="empty">沉淀的句子没读出来：${esc(fail(e))}。<a href="#" data-mine-retry="sunk">再试一次</a></p>`;
      }
    );
    return `<div id="${host}"><p class="boot mono">正在读沉淀的句子…</p></div>`;
  }
  const facetName = (k) =>
    ({
      principle: '原理',
      capability: '能做什么',
      scenario: '适用场景',
      limit: '局限',
      steps: '步骤',
      strength: '优点',
      setup: '怎么接入',
      license: '开源还是收费',
      composition: '构成与指标',
      scores: '当前成绩',
      issues: '已知问题',
    })[k] || k;
  const topicName = (id) => {
    const t = H.topics.byId(id);
    return t ? t.q : id;
  };
  // 对话的答案里能挑的句子：按段落和条目切开
  const picks = (html) =>
    html
      .split(/<\/(?:p|li|h\d)>/)
      .map((x) =>
        x
          .replace(/<[^>]+>/g, '')
          .replace(/\s+/g, ' ')
          .trim()
      )
      .filter((x) => x.length >= 12)
      .slice(0, 8);

  // 去向一行：做完一件事，说结果在哪，带一条链接，九秒后自己收起。undo 是一个「撤销」，点了跑 undo.run
  let doneT = 0,
    undoFn = null;
  function done(text, href, label, back, undo) {
    let el = $('#doneline');
    if (!el) {
      el = document.createElement('div');
      el.id = 'doneline';
      el.className = 'doneline';
      el.setAttribute('role', 'status');
      document.body.appendChild(el);
    }
    undoFn = undo && undo.run ? undo.run : null;
    el.innerHTML = `${esc(text)}${href ? ` <a href="${href}" data-done-go="1"${back ? ` data-back-to="${back[0]}" data-back-label="${esc(back[1])}"` : ''}>${esc(label || '去看 →')}</a>` : ''}${undoFn ? ` <button class="dlx undo" data-done-undo="1">${esc(undo.label || '撤销')}</button>` : ''}<button class="dlx" data-done-x="1" aria-label="收起">×</button>`; // 带来处：去的那一页左上角写回到哪
    el.classList.add('show');
    clearTimeout(doneT);
    doneT = setTimeout(() => el.classList.remove('show'), 9000);
  }

  // ── 事件 ──────────────────────────────────
  // 确认底片里的「先不」和「← 回到…」：关底片，人留在原来那一页。app.js 的返回键会直接关底片，这里在捕获阶段先接住自己底片的那一个；课题任务的底片关了又没开始的，做 after
  document.addEventListener(
    'click',
    (e) => {
      const el = e.target.closest && e.target.closest('#sheet [data-back]');
      if (!el || !cur || el.disabled) return;
      e.preventDefault();
      e.stopPropagation();
      H.closeSheet();
      const after = cur.job ? cur.after : null;
      cur = null;
      if (after) after();
    },
    true
  );
  document.addEventListener('click', (e) => {
    const t = e.target;
    let el;
    if (job && mine(job) && t.closest('#sheet')) {
      if (t.closest('[data-job-go]')) {
        e.preventDefault();
        goRunJob('retry');
        return;
      }
      if (t.closest('[data-import-go]')) {
        e.preventDefault();
        goRunJob('import');
        return;
      }
    }
    if (st && mine(st) && t.closest('#sheet')) {
      // 沉淀底片上的每一下
      if ((el = t.closest('[data-ps-pick]'))) {
        e.preventDefault();
        st.text = st.src.picks[+el.dataset.psPick] || '';
        paint(st, sheetHTML());
        return;
      }
      if ((el = t.closest('[data-ps-card]'))) {
        e.preventDefault();
        st.card = el.dataset.psCard;
        st.facet = '';
        if (!D.cards[st.card])
          API.get('/kb/nodes/' + encodeURIComponent(st.card)).then(
            (c) => {
              if (c && c.id) {
                D.cards[c.id] = c;
                if (st && st.card === c.id && mine(st)) paint(st, sheetHTML());
              }
            },
            () => {}
          );
        paint(st, sheetHTML());
        return;
      }
      if ((el = t.closest('[data-ps-new]'))) {
        e.preventDefault();
        st.card = 'new';
        st.facet = '';
        paint(st, sheetHTML());
        return;
      }
      if ((el = t.closest('[data-ps-unpick]'))) {
        e.preventDefault();
        st.card = '';
        st.facet = '';
        paint(st, sheetHTML());
        return;
      }
      if ((el = t.closest('[data-ps-kind]'))) {
        e.preventDefault();
        st.kind = el.dataset.psKind;
        st.facet = '';
        paint(st, sheetHTML());
        return;
      }
      if ((el = t.closest('[data-ps-facet]'))) {
        e.preventDefault();
        st.facet = el.dataset.psFacet;
        paint(st, sheetHTML());
        return;
      }
      if ((el = t.closest('[data-ps-go]'))) {
        e.preventDefault();
        go();
        return;
      }
    }
    if ((el = t.closest('[data-done-go]'))) {
      el.closest('#doneline').classList.remove('show');
      if (el.getAttribute('href') === '#tasks' && H.common && H.common.show) {
        e.preventDefault();
        H.common.show('#tasks');
      }
      return;
    } // 任务面板是一块面板，不改地址
    if ((el = t.closest('[data-done-x]'))) {
      e.preventDefault();
      el.closest('#doneline').classList.remove('show');
      return;
    }
    if ((el = t.closest('[data-done-undo]'))) {
      e.preventDefault();
      el.closest('#doneline').classList.remove('show');
      if (undoFn) {
        const f = undoFn;
        undoFn = null;
        f();
      }
      return;
    }
    if ((el = t.closest('[data-rd-pick]'))) {
      e.preventDefault();
      const st = cur;
      if (!st || st.busy) return;
      st.depth = el.dataset.rdPick;
      paint(st, researchHTML(st));
      return;
    }
    if ((el = t.closest('[data-rd-go]'))) {
      e.preventDefault();
      goResearch();
      return;
    }
    if ((el = t.closest('[data-tj-pick]'))) {
      e.preventDefault();
      const st = cur;
      if (!st || st.busy) return;
      st.depth = el.dataset.tjPick;
      paint(st, jobHTML(st));
      return;
    }
    if ((el = t.closest('[data-tj-dig]'))) {
      e.preventDefault();
      const st = cur;
      if (!st || st.busy) return;
      st.kind = 'dig';
      paint(st, jobHTML(st));
      return;
    } // 没材料的底片换成深挖的，估计是同一份，不用再读
    if ((el = t.closest('[data-tj-go]'))) {
      e.preventDefault();
      goJob();
      return;
    }
    if ((el = t.closest('[data-lead-go]'))) {
      e.preventDefault();
      goTrack();
      return;
    }
  });

  // 沉淀底片里的字：人在打字时才从框里读。搜卡片的框每打一个字重画候选，焦点和光标留在框里；句子的框只更新「写进去」那颗按钮
  document.addEventListener('input', (e) => {
    if (!st || !mine(st)) return;
    if (e.target.id === 'sink-q') {
      const pos = e.target.selectionStart;
      st.q = e.target.value;
      paint(st, sheetHTML());
      const q = $('#sink-q');
      if (q) {
        q.focus();
        q.setSelectionRange(pos, pos);
      }
    } else if (e.target.id === 'sink-t') {
      st.text = e.target.value;
      const b = $('#sheet-body [data-ps-go]');
      if (b && !st.busy) {
        b.disabled = !(st.text.trim() && st.card);
        b.textContent = !st.text.trim() ? '先挑一句，或者写一句' : !st.card ? '先找一张卡' : '写进去，标「我确认的」';
      }
    }
  });
  document.addEventListener('change', (e) => {
    if (st && mine(st) && e.target.id === 'sink-parent') st.parent = e.target.value;
  });
  // 导入成稿的底片：文本、地址、版次从框里读；选了文件就把文件读进文本框。只更新那一行字数和「开始」那颗按钮，不重画
  document.addEventListener('input', (e) => {
    if (!job || !mine(job) || job.kind !== 'import') return;
    if (e.target.id === 'imp-md') job.text = e.target.value;
    else if (e.target.id === 'imp-url') job.url = e.target.value;
    else if (e.target.id === 'imp-edition') job.edition = e.target.value;
    else return;
    const n = job.text.length,
      note = $('#imp-note'),
      go = $('#sheet-body [data-import-go]');
    if (note)
      note.innerHTML = `${esc(nf(n))} 字 · ${(job.text.match(/^#{1,3}\s/gm) || []).length} 节，至少 200 字。${job.cost}`;
    if (go) go.disabled = job.busy || n < 200;
  });
  document.addEventListener('change', (e) => {
    if (!job || !mine(job) || job.kind !== 'import' || e.target.id !== 'imp-file') return;
    const f = e.target.files && e.target.files[0];
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (!job || !mine(job)) return;
      job.name = f.name;
      job.text = String(reader.result || '');
      const box = $('#imp-md');
      if (box) box.value = job.text;
      const note = $('#imp-note');
      if (note)
        note.innerHTML = `${esc(nf(job.text.length))} 字 · ${(job.text.match(/^#{1,3}\s/gm) || []).length} 节，至少 200 字。${job.cost}`;
      const go = $('#sheet-body [data-import-go]');
      if (go) go.disabled = job.busy || job.text.length < 200;
      const tag = $('#sheet-body .import-file span');
      if (tag) tag.textContent = f.name;
    };
    reader.readAsText(f);
  });
  // ── 重试 / 导入成稿：确认底片 ──────────────────
  // 重试：失败的运行原样再排一次（POST /runs/{id}/retry，任务面板跟新的那一次），花的是同一种最近几次平均的 token。
  // 导入成稿：贴 markdown 全文或选一个文件，POST /kb/docs 作为一个任务跑（每一节问一次模型），面板跟着看进度
  const RETRY = {
    radar: [
      '深挖一期',
      (r) =>
        `对「${short(r.q, 40)}」再深挖一期，范围和上次一样${r.depth === 'deep' ? '，深入' : r.depth === 'quick' ? '，快速' : ''}。`,
    ],
    research: ['研究', (r) => `对「${short(r.q, 40)}」再研究一次，${DEPTH[r.depth] || '标准'}深度，写一份报告。`],
    synthesis: ['研究现状', () => '从树上的证据再写一版研究现状。'],
    slide: ['一页演示', (r) => `再做一次这一页：「${short(r.q, 40)}」。`],
    review: ['回顾', (r) => `再写一遍${r.q}，读的还是那段时间的记录。`],
  };
  const nf = (n) => (n || 0).toLocaleString('zh-CN');
  let job = null;
  const rowOf = (x) => ({
    status: x.status,
    tt: x.total_tokens || x.tt || 0,
    started: x.started_at || x.started,
    finished: x.finished_at || x.finished,
  });
  function retry(id, el) {
    const run = (C.runs || []).find((x) => x.id === id);
    if (!run) {
      toast('没找到这一次。');
      return;
    }
    const k = RETRY[run.type];
    if (!k) {
      toast('这一种不能在这里重试。');
      return;
    }
    job = cur = { kind: 'retry', run, cost: '', busy: false, err: '' };
    hidePanel('tasks');
    H.openSheet(
      runJobHTML(),
      { kind: 'card', id: `retry:${id}`, label: '重试' },
      { label: '回到任务面板', el: null, scrollY: window.scrollY, view: 'tasks' }
    );
    API.get('/runs', { type: run.type, limit: 20 }).then(
      (r) => {
        if (!job || job.kind !== 'retry' || job.run.id !== id) return;
        const rows = (r.runs || [])
          .filter((x) => run.type !== 'radar' || (x.scope || 'industry') === 'agent')
          .map(rowOf);
        job.cost = costOf(rows, k[0]);
        if (mine(job)) paint(job, runJobHTML());
      },
      (e) => {
        if (job && job.kind === 'retry') {
          job.cost = `上几次花了多少没读到：${fail(e)}。`;
          if (mine(job)) paint(job, runJobHTML());
        }
      }
    );
  }
  function importDoc(el) {
    job = cur = { kind: 'import', text: '', name: '', url: '', edition: '', busy: false, err: '' };
    job.cost = costOf((C.runs || []).filter((x) => x.type === 'import').map(rowOf), '导入成稿');
    H.openSheet(
      runJobHTML(),
      { kind: 'card', id: 'import', label: '导入成稿' },
      el ? H.originFrom(el, '回到成稿') : { label: '回到成稿', el: null, scrollY: window.scrollY, view: 'studio' }
    );
  }
  // 重试 / 导入的那张。别叫 jobHTML：课题的 jobHTML(st) 在上面，同名会被后面这个盖掉，课题的确认底片就空了
  function runJobHTML() {
    if (!job) return '';
    if (job.kind === 'retry') {
      const r = job.run,
        k = RETRY[r.type];
      return `<div data-confirm="retry"><div class="k"><span>重试</span><span class="en">run it again</span><span>点了开始才调模型</span></div><h2>${esc(r.q || k[0])}</h2>${r.err ? `<p class="mono" style="${NOTE}">上次没成：${esc(short(r.err, 120))}</p>` : ''}<p>${k[1](r)}</p><p>${job.cost || '正在读上几次花了多少…'}</p>${busyHTML(job, '重试', 'data-job-go="1"')}</div>`;
    }
    const n = job.text.length,
      secs = (job.text.match(/^#{1,3}\s/gm) || []).length,
      ready = n >= 200;
    return `<div data-confirm="import"><div class="k"><span>导入成稿</span><span class="en">read an essay</span><span>点了开始才调模型</span></div>
      <h2>导入成稿</h2><p>贴 markdown 全文，或者选一个 .md 文件。读的时候每一节问一次模型，知识点和案例进树。同一地址导过会原地重读。</p>
      <textarea class="sinkq" id="imp-md" rows="10" placeholder="# 标题&#10;&#10;## 1 第一节&#10;正文…" aria-label="成稿的 markdown 全文">${esc(job.text)}</textarea>
      <div class="import-file mono"><label>文件 <input type="file" id="imp-file" accept=".md,.markdown,.txt"></label><span>${esc(job.name || '没有选文件')}</span></div>
      <input class="sinkq" id="imp-url" type="url" placeholder="来源地址（可选）" value="${esc(job.url)}" aria-label="来源地址"><input class="sinkq" id="imp-edition" type="text" placeholder="版次（可选，比如 第三版）" value="${esc(job.edition)}" aria-label="版次">
      <p class="mono" id="imp-note" style="${NOTE}">${n ? `${nf(n)} 字 · ${secs} 节` : '还没有文本'}，至少 200 字。${job.cost}</p>${job.err ? errHTML(job.err) : ''}${busyHTML(job, '开始', `data-import-go="1"${ready ? '' : ' disabled'}`)}</div>`;
  }
  function goRunJob(which) {
    if (!job || job.busy) return;
    job.busy = true;
    job.err = '';
    paint(job, runJobHTML());
    const done = (r) => {
      job.busy = false;
      cur = null;
      H.closeSheet();
      if (window.HUB.studio && H.studio.refreshStage) H.studio.refreshStage(true); // 刚排上的一次（重做的一页在舞台上）
      const run = r && r.run;
      if (run && run.id && H.common && H.common.followRun) H.common.followRun(run.id);
    };
    const fail2 = (e) => {
      if (!job) return;
      job.busy = false;
      job.err = fail(e);
      paint(job, runJobHTML());
    };
    if (which === 'retry') API.send('POST', `/runs/${job.run.id}/retry`).then(done, fail2);
    else
      API.send('POST', '/kb/docs', { markdown: job.text, url: job.url.trim(), edition: job.edition.trim() }).then(
        done,
        fail2
      );
  }
  // 「我的 › 足迹」：按需读（GET /api/trails），每一行是一条足迹，点了由 app.js 的 openTrail 重走
  function trailsHTML() {
    const host = 'mine-trails-' + ++seq;
    API.get('/trails').then(
      (r) => {
        const el = document.getElementById(host);
        if (!el) return;
        const rows = (r && r.trails) || [];
        el.innerHTML = rows.length
          ? `<ul class="mine wide trails">${rows.map((t) => `<li class="row"><a href="#/lib/tree" data-trail-open="${esc(t.id)}"><span class="src mono">${esc(t.saved ? '★ 保存的' : '走过的')} · ${esc(fmtMD(t.updated_at))} · ${t.steps.length} 站 · ${t.page === 'map' ? '在地形图上' : '在文字页上'}</span><span class="ti">${esc(t.name || t.steps.map((s) => s.label).join(' › '))}</span></a></li>`).join('')}</ul>`
          : '<p class="empty">还没有走过。去「探索 › 漫游」走一走，走过两站就能「保存足迹」。</p>';
      },
      (e) => {
        const el = document.getElementById(host);
        if (el) el.innerHTML = `<p class="empty">足迹没读出来：${esc(fail(e))}。</p>`;
      }
    );
    return `<div id="${host}"><p class="boot mono">正在读足迹…</p></div>`;
  }
  document.addEventListener(
    'click',
    (e) => {
      const el = e.target.closest('[data-trail-open]');
      if (!el) return;
      e.preventDefault();
      e.stopPropagation();
      if (H.openTrail) H.openTrail(el.dataset.trailOpen);
    },
    true
  ); // 捕获阶段先接住自己的那一个：不改地址，直接重走
  H.paths = {
    startResearch,
    topicJob,
    followLead,
    sink,
    retry,
    importDoc,
    costOf,
    done,
    cardHTML,
    newCard,
    renderNewCard,
    mineHTML,
    trailsHTML,
    topicName,
    picks,
    state: P,
  };
})();
