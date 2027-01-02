// topics.js — 课题：列表、课题页。每一个课题都从接口读（/research-topics），用同一份模板。地址以 #/topics 开头。
// 列表：跟踪中的、已归档的；「新建课题」的表单（勾了先深挖一期的，建好以后在课题页上给 paths.js 的确认底片）、「快速研究…」的表单。
// 课题页：研究现状（每条说法、它的出处、你对它的态度）、争议、未解、这一版的变化和两版的差异、我的思考、历史、关联的卡片、成果、归档。
// 页面开着时有任务在跑就每 5 秒重读一遍（watch），都结束了重画一次；离开页面就不看了。接在 explore.js 之后。
// 课题页画在 #topics 里，用原型里课题页的那套字和行距（.topic 下面的规则；定位在 c2.css 里改回跟着文档走）。
(function () {
  const H = window.HUB,
    L = H && H.library;
  if (!H || !L) return;
  const { $, $$, esc, D, S, toast, fmtDate, fmtMD, short, LOADING, errLine } = H;
  const API = H.API;
  const nf = (n) => (n || 0).toLocaleString('zh-CN');
  const wan = (n) => (n ? `${(n / 1e4).toFixed(1)} 万` : '');
  const NATURE = { fact: '事实', mechanism: '机制', measurement: '实测结果', practice: '做法', prediction: '预测' };
  const EVID = { unverified: '待证实', single: '单一来源', cross: '交叉验证', consensus: '共识或已复现' };
  const EVID_GLYPH = { single: 'single', cross: 'independent', consensus: 'consensus' }; // 待证实没有字形
  const TRIGGER = { dig: '深挖之后', report: '报告之后', weekly: '每周', manual: '手动' };
  const TYPE = { radar: '深挖', research: '报告', synthesis: '研究现状' };
  const STATUS = { queued: '排队中', running: '进行中', completed: '完成', failed: '失败', cancelled: '取消' };
  const DEPTH = { quick: '快速研究', standard: '标准研究', deep: '深入' };
  const READ = { fulltext: '读了全文', snippet: '只读了摘要', none: '没读到正文' };
  const OPEN = (st) => st === 'queued' || st === 'running';
  const LIVE = (c) => c.disposition !== 'retired';
  const fail = (e) => (e && e.message) || String(e);

  // V.list：课题名单的轻一份（搜索面板、成果的「归入课题」、对话的上下文读它，启动时先读一遍，之后每次画列表时换）。
  // V.form：列表上开着的表单；V.draft：表单里打到一半的字。V.cur：现在开着的课题页（接口的那一份）；V.ui：页面上开着的小东西
  const V = {
    list: [],
    counts: { tracking: 0, archived: 0 },
    form: '',
    draft: { quick: '', q: '', why: '', dig: false },
    busy: false,
    cur: null,
    req: 0,
    ui: null,
    pending: null,
  };
  const ui = () => V.ui || (V.ui = { rejected: false, correct: '', noteDraft: '' });
  const onList = () => /^#\/topics\/?$/.test(location.hash || '') && !$('#topics').hidden;
  const onPage = (id) => (location.hash || '') === '#/topics/' + id && !$('#topics').hidden;
  const remember = (t) => {
    const row = { id: t.id, q: t.question, why: t.why || '', status: t.status, version: t.version || null };
    const i = V.list.findIndex((x) => x.id === t.id);
    if (i >= 0) V.list[i] = row;
    else V.list.unshift(row);
  };
  const byId = (id) =>
    V.list.find((x) => x.id === id) ||
    (V.cur && V.cur.topic && V.cur.topic.id === id
      ? { id, q: V.cur.topic.question, why: V.cur.topic.why || '', status: V.cur.topic.status }
      : null);

  // ── 路由 ──────────────────────────────────
  function route() {
    const h = location.hash || '',
      host = $('#topics');
    if (!h.startsWith('#/topics')) {
      if (!host.hidden) leave();
      return;
    }
    if (host.hidden) enter();
    const id = decodeURIComponent(h.slice(2).split('/')[1] || '');
    if (latestId !== id) latestId = '';
    if (id) renderPage(id, true);
    else {
      stopWatch();
      renderList(true);
    }
    H.navShow(true);
  }
  function enter() {
    if (S.view === 'home' && !document.body.classList.contains('locked')) S.scrollY = window.scrollY;
    S.view = 'topics';
    document.body.dataset.view = 'topics';
    $('#stroll').hidden = true;
    $('#topic').hidden = true;
    $('#library').hidden = true;
    $('#explore').hidden = true;
    $('#topics').hidden = false;
    $('#studio').hidden = true;
    document.body.classList.add('locked');
  }
  function leave() {
    $('#topics').hidden = true;
    stopWatch();
    if ((location.hash || '').startsWith('#/topics'))
      history.replaceState(null, '', location.pathname + location.search);
    S.view = 'home';
    document.body.dataset.view = 'home';
    document.body.classList.remove('locked');
    window.scrollTo(0, S.scrollY);
    H.afterLeave();
  }
  function escKey() {
    if (/^#\/topics\/./.test(location.hash)) {
      location.hash = '#/topics';
      return true;
    }
    if (V.form) {
      V.form = '';
      V.draft = { quick: '', q: '', why: '', dig: false };
      renderList(false);
      return true;
    }
    return false;
  }

  // ── 列表 ──────────────────────────────────
  async function readList() {
    const r = await API.get('/research-topics', { status: 'all' });
    const rows = r.topics || [];
    V.counts = r.counts || { tracking: 0, archived: 0 };
    V.list.splice(
      0,
      V.list.length,
      ...rows.map((t) => ({ id: t.id, q: t.question, why: t.why || '', status: t.status, version: t.version || null }))
    );
    return rows;
  }
  const revised = (c) => ['revised', 'new', 'retired'].includes(c.disposition);
  const changes = (v) =>
    (Array.isArray(v?.claims) ? v.claims : [])
      .filter(revised)
      .sort(
        (a, b) =>
          ['revised', 'new', 'retired'].indexOf(a.disposition) - ['revised', 'new', 'retired'].indexOf(b.disposition)
      );
  const claimText = (c) => (c.reader_state === 'corrected' && c.reader_text ? c.reader_text : c.text);
  // 列表只用接口已送到的摘要。轻量行没有修订详情时，点击进入对应课题再读取。
  function rowHTML(t, i) {
    const v = t.version,
      claims = Array.isArray(t.claims) ? t.claims : [],
      archived = t.status === 'archived';
    const delta = changes(v).concat(claims.filter(revised));
    const changed =
      delta.find((c) => c.disposition === 'revised' && c.reader_state !== 'rejected') ||
      delta.find((c) => c.disposition === 'new' && c.reader_state !== 'rejected');
    const label = changed?.disposition === 'revised' ? '修订' : '新增';
    const other = claims.filter((c) => !changed || (changed.id ? c.id !== changed.id : c.text !== changed.text));
    const href = '#/topics/' + encodeURIComponent(t.id);
    return `<li class="trow rv" data-id="${esc(t.id)}">
      <span aria-hidden="true" class="tp-number">${String(i + 1).padStart(2, '0')}</span>
      <div class="tp-entry">
        <a class="tq display" href="${href}">${esc(t.question)}</a>
        ${t.why ? `<p class="twhy">${esc(t.why)}</p>` : ''}
        ${changed ? `<p class="tp-latest"><b>${label}</b>${esc(claimText(changed))}</p>` : ''}
        ${other.length ? `<details class="tp-more"><summary>${changed ? '另有 ' : ''}${other.length} 条判断</summary><ul class="thead">${other.map((c) => `<li>${esc(claimText(c))}</li>`).join('')}</ul></details>` : ''}
      </div>
      <div class="tm mono">
        ${t.changes ? `<a class="chg" href="${href}" data-tp-latest="${esc(t.id)}"><span>${esc(t.changes)} 处新变化</span><i>↗</i></a>` : ''}
        <span>${v ? `第 ${v.number} 版 · ${TRIGGER[v.trigger] || esc(v.trigger)}` : '还没有研究现状'}${archived ? ' · 已归档' : ''}</span>
        <span>建于 ${fmtMD(t.created_at)}${t.updated_at && t.updated_at.slice(0, 10) !== t.created_at.slice(0, 10) ? ' · 更新 ' + fmtMD(t.updated_at) : ''}</span>
        ${t.cards || t.runs ? `<span>${[t.cards ? t.cards + ' 张卡' : '', t.runs ? t.runs + ' 次研究' : ''].filter(Boolean).join(' · ')}</span>` : ''}
      </div></li>`;
  }
  const EMPTY =
    '<li class="empty">还没有跟踪中的课题。课题是一个要跟得久的问题。每次深挖、写报告之后，机器把「现在知道什么」写成研究现状，你确认、修正、驳过的留在上面。第一个课题从三处来：探索 › 漫游里一条线索的「跟一跟」，成果 › 报告里一份报告的「存为课题」，或者这里的「新建课题」。</li>';
  function formHTML() {
    if (V.form === 'quick')
      return `<form class="fnew in" data-form="quick"><div class="fh2 mono">[ 快速研究 · 几分钟，不建课题，报告进成果 › 报告，标「未归入课题」 ]</div>
      <label>问一句<input name="q" type="text" value="${esc(V.draft.quick)}" placeholder="例如：Agent Memory 和 Context Engineering 有哪些新进展？" required autocomplete="off"></label>
      <div class="acts"><button class="btn acc" type="submit">看要花多少 →</button><button class="btn ghost" type="button" data-form-close="1">取消</button></div></form>`;
    if (V.form !== 'new') return '';
    return `<form class="fnew in" data-form="new"><div class="fh2 mono">[ 新建课题 · 一个要跟得久的问题。建好的课题是空的，深挖一期或写一份报告之后才有研究现状 ]</div>
      <label>问题<input name="q" type="text" value="${esc(V.draft.q)}" placeholder="例如：Agent 如何进行有效评测？" required autocomplete="off"></label>
      <label>为什么<textarea name="why" rows="2" placeholder="一句话：为什么值得长期跟">${esc(V.draft.why)}</textarea></label>
      <label class="chk"><input type="checkbox" name="dig"${V.draft.dig ? ' checked' : ''}>建好先深挖一期</label>
      <div class="acts"><button class="btn acc" type="submit"${V.busy ? ' disabled' : ''}>${V.busy ? '正在建…' : '建课题 →'}</button><button class="btn ghost" type="button" data-form-close="1"${V.busy ? ' disabled' : ''}>取消</button></div></form>`;
  }
  const head = (
    meta
  ) => `<div class="lib-top in"><h1 class="lib-h">课题</h1></div><div class="lib-meta mono in d1">${meta}</div>
    <div class="verbs in d1"><button class="v1" data-form-toggle="new">新建课题 →</button><button class="vx" data-form-toggle="quick">快速研究…</button></div>`;
  function renderList(page) {
    $('#topics').onscroll = null;
    const req = ++V.req;
    const meta = `跟踪中 ${V.counts.tracking} · 已归档 ${V.counts.archived}`;
    $('#topics').innerHTML = `<div class="lib-inner wide">${head(meta)}${formHTML()}${LOADING}</div>`;
    readList().then(
      (rows) => {
        if (req !== V.req || !onList()) return;
        const live = rows.filter((t) => t.status !== 'archived'),
          gone = rows.filter((t) => t.status === 'archived');
        $('#topics').innerHTML = `<div class="lib-inner wide">
        ${head(`跟踪中 ${live.length} · 已归档 ${gone.length}`)}${formHTML()}
        <h3 class="lib-sec in d2"><span>跟踪中的课题</span><span class="en">following · ${live.length}</span></h3>
        <ol class="tlist">${live.map(rowHTML).join('') || EMPTY}</ol>
        ${gone.length ? `<h3 class="lib-sec in d2"><span>已归档</span><span class="en">archived · ${gone.length}</span></h3><ol class="tlist">${gone.map(rowHTML).join('')}</ol>` : ''}
      </div>`;
        if (V.form) {
          $('#topics').scrollTop = 0;
          const f = $('.fnew input[name=q]');
          if (f) {
            if (f.value) f.setSelectionRange(f.value.length, f.value.length);
            f.focus({ preventScroll: true });
          }
        } else $('#topics').scrollTop = 0;
        // 搭一页：课题一个一个立起来，一行 140ms。位置不动的重画：骨架撤掉，行进视口时浮现
        if (page) H.enter($('#topics'), { rows: '.tlist > li', step: 140, from: 360, cap: 6, fade: true });
        else {
          H.enter($('#topics'), null);
          reveal();
        }
      },
      (err) => {
        if (req !== V.req || !onList()) return;
        $('#topics').innerHTML = `<div class="lib-inner wide">${head(meta)}${formHTML()}${errLine(err)}</div>`;
        H.wireRetry($('#topics'), () => renderList(false));
      }
    );
  }
  // 位置不动的重画现在这一页（任务结束了、从别的空间回来）
  function rerender() {
    if ($('#topics').hidden) return;
    if (/^#\/topics\/./.test(location.hash || '')) {
      if (V.cur) refresh();
    } else renderList(false);
  }
  const reveal = () => {
    const rows = $$('#topics .rv');
    if (!rows.length) return;
    const red = H.REDUCE || document.documentElement.classList.contains('no-scrub');
    if (!('IntersectionObserver' in window) || red) {
      rows.forEach((x) => x.classList.add('in'));
      return;
    }
    const io = new IntersectionObserver(
      (es) =>
        es.forEach((e) => {
          if (e.isIntersecting) {
            e.target.classList.add('in');
            io.unobserve(e.target);
          }
        }),
      { root: $('#topics'), rootMargin: '0px 0px 6% 0px' }
    );
    rows.forEach((x) => io.observe(x));
  };
  // 搜索面板的「新建课题」「快速研究」叫这里：地址换到列表上，表单开着。已经在列表上就只重画
  function openForm(kind, q) {
    V.form = kind;
    if (q) V.draft.quick = q;
    if (onList()) renderList(false);
    else location.hash = '#/topics';
  }

  // ── 课题页 ────────────────────────────────
  const frame = (inner, arrival) =>
    `<div class="topic topic-page"><div class="topic-inner"><div class="body${arrival ? ' in' : ''}">${inner}</div><aside class="margin"></aside></div></div>`;
  const crumbs = (t) =>
    `<nav class="tp-crumb"><a class="back" href="#/topics">← 课题列表</a>${t ? `<span>${t.status === 'archived' ? '已归档' : '跟踪中'}</span>` : ''}</nav>`;
  function navigateTopic(el) {
    if (!el) return;
    const host = $('#topics');
    const y = el.getBoundingClientRect().top - host.getBoundingClientRect().top + host.scrollTop - 80;
    const motion =
      !H.REDUCE &&
      !matchMedia('(prefers-reduced-motion: reduce)').matches &&
      !document.documentElement.classList.contains('no-scrub');
    host.scrollTo({ top: y, behavior: motion ? 'smooth' : 'instant' });
    el.focus({ preventScroll: true });
  }
  let latestId = '';
  function renderPage(id, arrival) {
    const req = ++V.req;
    if (!V.cur || V.cur.topic.id !== id) {
      V.cur = null;
      V.ui = null;
    }
    $('#topics').innerHTML = frame(crumbs(null) + `<div class="k mono"><span>课题</span></div>` + LOADING, false);
    $('#topics').scrollTop = 0;
    API.get('/research-topics/' + id).then(
      (d) => {
        if (req !== V.req || !onPage(id)) return;
        V.cur = d;
        paintPage(arrival);
        afterPaint();
        if (latestId === id) {
          latestId = '';
          const section = $('#topics .tp-proof') || $('#topics #research') || $('#topics .topic h1');
          navigateTopic(section);
        }
      },
      (err) => {
        if (req !== V.req || !onPage(id)) return;
        $('#topics').innerHTML = frame(crumbs(null) + errLine(err), false);
        H.wireRetry($('#topics'), () => renderPage(id, false));
      }
    );
  }
  // 重读现在开着的课题，位置不动地重画
  function refresh() {
    const id = V.cur && V.cur.topic.id;
    if (!id) return;
    API.get('/research-topics/' + id).then(
      (d) => {
        if (!onPage(id)) return;
        V.cur = d;
        paintPage(false);
        afterPaint();
      },
      () => {}
    );
  }
  const repaint = () => {
    if (!V.cur) return;
    paintPage(false);
    afterPaint();
  };
  // 画完以后：修正的框开着就把焦点放回去；等着开的确认底片（跟一跟建好以后深挖的确认）；有任务在跑就看着
  function afterPaint() {
    const d = V.cur;
    if (!d) return;
    remember(d.topic);
    if (V.ui && V.ui.correct) {
      const ta = $('#topics [data-say-form] textarea');
      if (ta) ta.focus();
    }
    // 等着开的确认底片（跟一跟建好以后深挖的那张）：前一张底片关上要 360 毫秒才收起，晚了这一会儿再开，不被它带走
    if (V.pending) {
      const p = V.pending;
      V.pending = null;
      setTimeout(() => {
        if (V.cur && onPage(V.cur.topic.id)) job(p.kind, p.after);
      }, 400);
    }
    if ((d.runs || []).some((r) => OPEN(r.status))) watch(d.topic.id);
  }
  function paintPage(arrival) {
    const d = V.cur,
      t = d.topic,
      keep = $('#topics').scrollTop;
    $('#topics').innerHTML = frame(
      headHTML(t) +
        proofHTML(d.version) +
        researchHTML(d) +
        notesHTML(d) +
        histHTML(d) +
        cardsHTML(d) +
        reportsHTML(d) +
        endHTML(t),
      arrival
    );
    const heads = $$('#topics .topic .body > h3.sec, #topics .tp-proof, #topics .tp-open');
    const contents = $('#topics .topic-inner > .margin');
    heads.forEach((section) => {
      section.tabIndex = -1;
    });
    contents.innerHTML = `<nav class="tp-contents" aria-label="课题目录"><span class="mono">本页目录</span>${heads
      .map((section, i) => {
        const title = section.dataset.heading || section.querySelector('span').textContent;
        return `<button type="button"><i>${String(i + 1).padStart(2, '0')}</i>${esc(title)}</button>`;
      })
      .join('')}</nav>`;
    const links = $$('button', contents);
    links.forEach((link, i) => {
      link.onclick = () => navigateTopic(heads[i]);
    });
    const host = $('#topics');
    host.scrollTop = arrival ? 0 : keep;
    let active = -1;
    host.onscroll = () => {
      if (!contents.isConnected || !contents.offsetWidth) return;
      const last = host.scrollTop + host.clientHeight >= host.scrollHeight - 2;
      let next = last ? heads.length - 1 : 0;
      if (!last)
        heads.forEach((h, i) => {
          if (h.getBoundingClientRect().top <= 115) next = i;
        });
      if (next === active) return;
      links[active]?.removeAttribute('aria-current');
      links[next]?.setAttribute('aria-current', 'location');
      active = next;
    };
    host.onscroll();
  }
  function headHTML(t) {
    const v = t.version,
      archived = t.status === 'archived';
    const bare = !(t.runs > 0) && !(t.cards > 0); // 没跑过任务，也没关联卡片：研究现状没有材料可写，先不给这个动词
    return `${crumbs(t)}
      <div class="k mono"><span>课题</span><span>建于 ${fmtDate(t.created_at)}</span>${t.updated_at && t.updated_at.slice(0, 10) !== t.created_at.slice(0, 10) ? `<span>更新于 ${fmtDate(t.updated_at)}</span>` : ''}<span>${v ? `研究现状 · 第 ${v.number} 版` : '还没有研究现状'}</span>${t.cards ? `<span>${t.cards} 张卡</span>` : ''}<span>${t.runs} 次研究</span></div>
      <h1 class="q" tabindex="-1">${esc(t.question)}</h1>
      ${t.why ? `<p class="why">${esc(t.why)}</p>` : ''}
      ${archived ? `<p class="rule">已归档${t.archived_at ? `，${fmtDate(t.archived_at)}` : ''}。恢复以后能再深挖、写报告。</p>` : `<div class="verbs"><button class="v1" data-job="dig">深挖一期 →</button><button class="vx" data-job="report">写一份报告</button>${v || !bare ? `<button class="vx" data-job="synthesize">${v ? '更新研究现状' : '生成研究现状'}</button>` : ''}<button class="vx" data-tp-note="1">${v ? '记个未解问题' : '写下想法'}</button></div>${v ? '' : bare ? '<p class="rule">还没有研究现状。先深挖一期或写一份报告，跑完会自动写第一版。</p>' : '<p class="rule">还没有研究现状。深挖一期或写一份报告之后会自动写第一版，也可以现在用已有的材料写一版。</p>'}`}`;
  }

  const proofLabels = { revised: '修订', new: '新增', retired: '退役' };
  // 同一条判断在两版间变了哪些字，用共同前后缀标出。只使用接口给出的旧句。
  function marked(before, after) {
    const left = Array.from(before),
      right = Array.from(after);
    let a = 0,
      b = 0;
    while (a < left.length && left[a] === right[a]) a++;
    while (b < Math.min(left.length, right.length) - a && left[left.length - b - 1] === right[right.length - b - 1])
      b++;
    const draw = (chars, tag) =>
      esc(chars.slice(0, a).join('')) +
      '<' +
      tag +
      '>' +
      esc(chars.slice(a, chars.length - b).join('')) +
      '</' +
      tag +
      '>' +
      esc(chars.slice(chars.length - b).join(''));
    return [draw(left, 'del'), draw(right, 'ins')];
  }
  function proofText(v, list) {
    const i = Math.max(
        0,
        list.findIndex((c) => c.id === ui().revision)
      ),
      c = list[i];
    const old = c.disposition === 'revised' ? c.change?.from || c.replaces_text || '' : '';
    const [before, after] = marked(old, c.text || '');
    const reason = c.change?.what || c.reason;
    const refs = Array.isArray(c.change?.evidence) ? c.change.evidence : [];
    const evs = (c.evidence || []).filter((e) => !refs.length || refs.some((n) => String(n) === String(e.n)));
    const said =
      c.reader_state === 'corrected' && c.reader_text
        ? ' · 你已修正'
        : c.reader_state === 'rejected'
          ? ' · 已驳回'
          : '';
    const state = c.stale ? '证据过时' : EVID[c.evidence_state] || '';
    return `<div class="tp-revisions${old ? ' split' : ''}">
      ${old ? `<div class="tp-before"><small>原判断</small><p>${before}</p></div>` : ''}
      <div class="tp-after"><small>${proofLabels[c.disposition]}${old ? '后' : ''}${state ? ' · ' + state : ''}${said}</small><p>${c.disposition === 'retired' ? `<del>${esc(c.text)}</del>` : after}</p></div>
    </div>
    ${reason ? `<p class="tp-reason">${esc(reason)}</p>` : ''}
    <div class="tp-sources">
      ${evs.length ? `<span>依据</span>${evs.map((e) => `<button data-ev="${esc(c.id)}" data-ev-n="${esc(e.n)}">[${esc(e.n)}] ${esc(short(evLabel(e), 32))}${e.supported === false ? ' · 未支持' : ''}</button>`).join('')}` : ''}
      ${LIVE(c) ? `<button class="tp-to-claim" data-goto-claim="${esc(c.id)}">查看判断 ↓</button>` : ''}
    </div>`;
  }
  function proofHTML(v) {
    if (!v || v.number <= 1) return '';
    const list = changes(v);
    if (!list.length) return '';
    const i = Math.max(
      0,
      list.findIndex((c) => c.id === ui().revision)
    );
    return `<section class="tp-proof" data-heading="本版变化" aria-label="本版变化">
      <header><h3>本版变化</h3><button data-diff-open="1">第 ${v.number - 1} 版 → 第 ${v.number} 版 ↗</button>
      ${list.length > 1 ? `<div class="tp-pages"><button data-tp-turn="-1" aria-label="上一处">←</button><span class="mono">${i + 1} / ${list.length}</span><button data-tp-turn="1" aria-label="下一处">→</button></div>` : ''}</header>
      <div class="tp-text" aria-live="polite">${proofText(v, list)}</div>
    </section>`;
  }

  // ── 研究现状 ──────────────────────────────
  const chip = (cls, label) => H.stateChip(cls, label);
  const said = { confirmed: '确认过', still: '仍然确认过', corrected: '修正过', rejected: '驳回过' };
  // 一条说法。你修正过的，你的说法是正文，机器原来写的退成一句小字。驳回过的划掉，收在「你驳回过的」那一组里
  function claimHTML(c, no) {
    const corrected = c.reader_state === 'corrected' && c.reader_text;
    const ch = c.disposition === 'new' ? '新增' : c.disposition === 'revised' ? '修订' : '';
    return `<li class="claim${c.reader_state === 'rejected' ? ' retired' : ''}" id="claim-${c.id}" data-claim="${c.id}">
      <div class="g">${H.GLYPH[EVID_GLYPH[c.evidence_state]] || ''}</div>
      <div><p class="tx">${no ? `<span class="cno">${no}</span>` : ''}${esc(corrected ? c.reader_text : c.text)}</p>
        ${corrected ? `<p class="orig">机器原来写的是：${esc(c.text)}</p>` : ''}
        <div class="m">${chip(c.nature, NATURE[c.nature] || c.nature)}${chip(EVID_GLYPH[c.evidence_state] || 'unverified', EVID[c.evidence_state] || c.evidence_state)}${c.stale ? chip('stale', '过时') : ''}${ch ? `<span class="chgtag">这一版${ch}</span>` : ''}</div>
        ${changeHTML(c)}
        ${c.evidence.length ? `<div class="ev">${c.evidence.map((e) => evBtn(c, e)).join('')}</div>` : '<p class="why">没有记出处。</p>'}
        ${c.why ? `<p class="why">${esc(c.why)}</p>` : ''}
        ${readerLine(c)}
      </div></li>`;
  }
  // 新增、修订的缘由。修订写旧说法、变了什么、凭哪几条出处
  function changeHTML(c) {
    const k = c.disposition,
      ch = c.change || {};
    if (k !== 'new' && k !== 'revised') return '';
    const evs = Array.isArray(ch.evidence) ? ch.evidence.filter((x) => +x > 0) : [];
    return `<div class="chg"><b>${k === 'new' ? '新增' : '修订'}</b>${esc(c.reason || '')}${k === 'revised' && ch.from ? `<span class="from">旧说法：<s>${esc(ch.from)}</s></span>` : ''}${k === 'revised' && ch.what ? `<span class="reason">变了什么：${esc(ch.what)}</span>` : ''}${evs.length ? `<span class="reason mono">凭的是：${evs.map((n) => `[${+n}]`).join(' ')}</span>` : ''}</div>`;
  }
  // 这一版退役的：上一版的说法原样留着，划掉，带退役的缘由（它们不算在现在的说法里，也不编号）
  function retiredHTML(c) {
    return `<li class="claim retired"><div class="g">${H.GLYPH[EVID_GLYPH[c.evidence_state]] || ''}</div><div><p class="tx">${esc(c.text)}</p>
      <div class="m">${chip(c.nature, NATURE[c.nature] || c.nature)}${chip(EVID_GLYPH[c.evidence_state] || 'unverified', EVID[c.evidence_state] || c.evidence_state)}<span class="chgtag">这一版退役</span></div>
      <div class="chg"><b>退役</b>${esc(c.reason || '接口没有给退役的缘由。')}</div></div></li>`;
  }
  // 你对这一条的态度，一行：确认 · 仍然确认 · 修正 · 驳回。说过以后这一行先写你说过什么、哪天，再留别的几个
  function readerLine(c) {
    const st = c.reader_state,
      when = c.reader_at ? fmtMD(c.reader_at) : '';
    const b = (k, l) => `<button data-say="${k}" data-claim="${c.id}">${l}</button>`;
    const rest = [
      st !== 'confirmed' ? b('confirmed', '确认') : '',
      st !== 'still' ? b('still', '仍然确认') : '',
      b('correct', '修正'),
      st !== 'rejected' ? b('rejected', '驳回') : '',
    ].filter(Boolean);
    if (V.ui && V.ui.correct === c.id)
      return `<form class="editform" data-say-form="${c.id}"><textarea name="text" rows="2" placeholder="照你的说法写一遍">${esc(V.ui.correctText || '')}</textarea><div class="acts"><button class="btn ghost" type="submit">记下我的说法</button><button class="btn ghost" type="button" data-say-x="1">先不</button></div></form>`;
    return `<div class="ca mono">${st ? `<span class="did">你 ${esc(when)} ${said[st] || esc(st)}</span>` : ''}${rest.join('')}</div>`;
  }
  const evLabel = (e) => {
    const r = e.ref || {};
    return e.kind === 'item'
      ? r.title || '资料'
      : e.kind === 'point'
        ? r.card
          ? r.card.name
          : '树上的知识点'
        : e.kind === 'case'
          ? `${r.team ? r.team + ' · ' : ''}${r.title || '案例'}`
          : e.kind === 'doc'
            ? `成稿《${r.title || ''}》`
            : '出处';
  };
  const evBtn = (c, e) =>
    `<button data-ev="${c.id}" data-ev-n="${e.n}"><b>[${e.n}] ${esc(short(evLabel(e), 44))}</b>${READ[e.read_depth] ? `<i>${READ[e.read_depth]}</i>` : ''}${e.supported === false ? '<i>出处不支持这一条</i>' : ''}</button>`;
  // 出处底片。和简报的来源底片一个样子：资料是标题（链到原文）、来源、日子、读了多深、原始来源、那句原文；知识点是卡和那句话；案例是题目和团队
  function evHTML(c, e) {
    const r = e.ref || {},
      cite = `<span class="cite">${e.n}</span>`,
      holds = `<h4>它撑着的这句话</h4><p>${esc(c.reader_state === 'corrected' && c.reader_text ? c.reader_text : c.text)}</p>`;
    const quote = e.quote ? `<div class="quote">${esc(e.quote)}</div>` : '';
    const bad = e.supported === false ? '<p>出处不支持这一条。</p>' : '';
    if (e.kind === 'item' && r.id)
      return `<div class="k"><span>出处</span><span class="en">evidence</span>${cite}<span>${esc(r.source_name || '')}</span>${r.published_at ? `<span>${fmtDate(r.published_at)}</span>` : ''}</div>
      <h2><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.title)} ↗</a></h2>
      <div class="sub"><span class="depth ${e.read_depth === 'fulltext' ? 'full' : ''}">${READ[e.read_depth] || '没记读了多深'}</span>${r.first_hand ? '<span>原始来源</span>' : ''}<a href="${esc(r.url)}" target="_blank" rel="noopener">在原文里看 ↗</a></div>
      ${quote}${bad}${holds}<div class="acts"><button class="btn ghost" data-item="${esc(r.id)}">在资料库里看这条 →</button></div>`;
    if (e.kind === 'point')
      return `<div class="k"><span>出处</span><span class="en">evidence</span>${cite}<span>${esc(r.card ? r.card.card_kind_label || '卡' : '知识点')}</span></div>
      <h2>${r.card ? `<a href="#/lib/card/${esc(r.card.id)}">${esc(r.card.name)} →</a>` : '树上的知识点'}</h2>
      <div class="pt"><div class="tx">${esc(r.text || '')}</div>${e.quote ? `<div class="q">${esc(e.quote)}</div>` : ''}<div class="m">${r.case ? `<span>写在案例「${esc(r.case.title)}」（${esc(r.case.team)}）里</span>` : ''}${r.item ? `<a href="${esc(r.item.url)}" target="_blank" rel="noopener">${esc(short(r.item.title, 48))} ↗</a><span>${esc(r.item.source_name || '')}${r.item.published_at ? ' · ' + fmtDate(r.item.published_at) : ''}${r.item.first_hand ? ' · 原始来源' : ''}</span>` : ''}</div></div>
      ${(r.docs || []).length ? `<h4>成稿里写到它的地方</h4><ul class="rel">${r.docs.map((p) => `<li><a href="#/studio/doc/${esc(p.doc.id)}/${encodeURIComponent((p.section || {}).number || '')}">${esc(p.doc.title)}</a><i>${esc(p.section ? `${p.section.number || ''} ${p.section.title || ''}` : '')}</i></li>`).join('')}</ul>` : ''}${bad}${holds}<div class="acts">${r.card ? `<button class="btn ghost" data-card="${esc(r.card.id)}">看这张卡 →</button>` : ''}${r.case ? `<button class="btn ghost" data-case="${esc(r.case.id)}">看这个案例 →</button>` : ''}</div>`;
    if (e.kind === 'case' && r.id)
      return `<div class="k"><span>出处</span><span class="en">evidence</span>${cite}<span>案例</span><span>${esc(r.team || '')}</span></div><h2>${esc(r.title || '案例')}</h2>${quote}${bad}${holds}<div class="acts"><button class="btn ghost" data-case="${esc(r.id)}">看这个案例 →</button></div>`;
    if (e.kind === 'doc' && r.id)
      return `<div class="k"><span>出处</span><span class="en">evidence</span>${cite}<span>成稿</span>${r.section ? `<span>${esc(r.section.number || '')} ${esc(r.section.title || '')}</span>` : ''}</div><h2><a href="#/studio/doc/${esc(r.id)}">${esc(r.title || '成稿')} →</a></h2>${quote}${bad}${holds}`;
    return `<div class="k"><span>出处</span><span class="en">evidence</span>${cite}</div><h2>${esc(evLabel(e))}</h2>${quote}${bad}${holds}<p class="mono" style="font-size:12.5px;color:var(--ink-2)">接口没有给这一条出处的详情。</p>`;
  }
  function openEvidence(claimId, n, el) {
    const d = V.cur;
    if (!d || !d.version) return;
    const c = d.version.claims.find((x) => x.id === claimId),
      e = c && c.evidence.find((x) => String(x.n) === String(n));
    if (!e) return;
    H.openSheet(
      evHTML(c, e),
      { kind: 'tp-ev', id: claimId + ':' + n, label: `[${n}] ${short(evLabel(e), 18)}` },
      el ? H.originFrom(el, '回到课题') : { label: '回到课题', view: 'topics', scrollY: $('#topics').scrollTop }
    );
  }
  function researchHTML(d) {
    const v = d.version;
    if (!v) return '';
    const all = v.claims.filter(LIVE),
      rejected = all.filter((c) => c.reader_state === 'rejected'),
      shown = all.filter((c) => c.reader_state !== 'rejected');
    const retired = v.claims.filter((c) => !LIVE(c)),
      cnt = v.counts || {};
    const no = new Map(all.map((c, i) => [c.id, i + 1]));
    const u = ui(),
      ds = v.disputes || [],
      ops = v.open || [],
      done = ops.filter((o) => o.done).length;
    const first = v.number <= 1;
    return `<h3 class="sec" id="research"><span>研究现状</span><span class="en">第 ${v.number} 版 · ${fmtMD(v.created_at)} · ${TRIGGER[v.trigger] || esc(v.trigger)} · ${all.length} 条</span></h3>
      ${v.summary ? `<p class="sum">${esc(v.summary)}</p>` : ''}
      <ol class="claims">${shown.map((c) => claimHTML(c, no.get(c.id))).join('') || '<li class="empty">这一版没有成立的说法。</li>'}</ol>
      ${rejected.length ? `<button class="more-btn" data-rejected-toggle="1" aria-expanded="${u.rejected ? 'true' : 'false'}">${u.rejected ? '收起' : '展开'}：你驳回过的 ${rejected.length} 条</button><ol class="claims rejected"${u.rejected ? '' : ' hidden'}>${rejected.map((c) => claimHTML(c, no.get(c.id))).join('')}</ol>` : ''}
      <h4 class="sub4">争议${ds.length ? ` · ${ds.length} 处` : ''}</h4>${ds.length ? `<ol class="dsps">${ds.map((x) => `<li>${esc(x.text)}<span class="refs mono">${(x.claims || []).map((id) => (no.get(id) ? `<button data-goto-claim="${esc(id)}" aria-label="去看第 ${no.get(id)} 条">[${no.get(id)}]</button>` : '')).join('')}</span></li>`).join('')}</ol>` : '<p class="empty">这一版没有记下争议。</p>'}
      <h4 class="sub4 tp-open" data-heading="未解问题">未解 · ${ops.length - done} 个没解决${done ? `，${done} 个解决了` : ''}</h4>
      <ol class="open">${ops.map((o) => `<li class="${o.done ? 'done' : ''}" data-open="${esc(o.id)}"><span>${esc(o.text)}${o.added_by === 'reader' ? '<i class="who">你加的</i>' : ''}</span><button class="opx mono" data-open-done="${esc(o.id)}" data-to="${o.done ? '' : '1'}">${o.done ? '撤销' : '解决了'}</button></li>`).join('')}</ol>
      <form class="open-add" data-open-form="1"><input type="text" name="text" value="${esc(ui().openDraft || '')}" placeholder="还没解决的一个问题" autocomplete="off" aria-label="加一个未解的问题"><button class="btn ghost" type="submit">记下</button></form>
      <h4 class="sub4">这一版的变化</h4>
      <p class="rule">${first ? `第一版：新增 ${cnt.new || 0} 条，没有上一版可比。` : `第 ${v.number} 版比第 ${v.number - 1} 版：新增 ${cnt.new || 0} · 修订 ${cnt.revised || 0} · 退役 ${cnt.retired || 0}。 <button class="linkish" data-diff-open="1">看两版的差异 →</button>`}</p>
      ${retired.length ? `<ol class="claims">${retired.map((c) => retiredHTML(c)).join('')}</ol>` : ''}
      <p class="rule">${H.GLYPH.single} 单一来源 · ${H.GLYPH.independent} 交叉验证 · ${H.GLYPH.consensus} 共识或已复现 · 没有字形的是待证实 · 虚线的圈是证据过时。点 [n] 看出处。</p>`;
  }
  // 你对一条说法说什么：确认、仍然确认、修正（带你的说法）、驳回。接口回这一条，换进现在这一份，位置不动地重画
  async function say(c, state, text) {
    if (V.busy) return;
    V.busy = true;
    try {
      const r = await API.send('PATCH', '/research-topics/claims/' + c.id, text ? { state, text } : { state });
      swapClaim(r.claim || c);
      if (V.ui) {
        V.ui.correct = '';
        V.ui.correctText = '';
      }
      toast(
        {
          confirmed: '记下了：你确认这一条。',
          still: '记下了：你仍然确认这一条。',
          corrected: '记下了你的说法。',
          rejected: '驳回了。它留在这里，划掉。',
        }[state]
      );
      repaint();
    } catch (e) {
      toast(`没记下：${fail(e)}`);
    }
    V.busy = false;
  }
  function swapClaim(c) {
    const d = V.cur;
    if (!d || !d.version) return;
    const i = d.version.claims.findIndex((x) => x.id === c.id);
    if (i >= 0) d.version.claims[i] = c;
    const j = (d.topic.claims || []).findIndex((x) => x.id === c.id);
    if (j >= 0) d.topic.claims[j] = { id: c.id, text: c.text, nature: c.nature, evidence_state: c.evidence_state };
  }
  // 两版的差异：两张版本的选择和差异本身。默认上一版到这一版
  function diffStep() {
    return { kind: 'tp-diff', id: V.cur.topic.id, label: '两版的差异' };
  }
  function diffShell(a, b, st) {
    const d = V.cur,
      opts = (sel) =>
        d.versions
          .map(
            (v) =>
              `<option value="${v.number}"${v.number === sel ? ' selected' : ''}>第 ${v.number} 版 · ${fmtMD(v.created_at)} · ${TRIGGER[v.trigger] || esc(v.trigger)}${v.total_tokens ? ` · ${wan(v.total_tokens)} token` : ''}</option>`
          )
          .join('');
    return `<div class="k"><span>两版的差异</span><span class="en">diff</span><span>${esc(short(d.topic.question, 26))}</span></div>
      <div class="tp-sel"><label>从<select data-diff-from="1">${opts(a)}</select></label><label>到<select data-diff-to="1">${opts(b)}</select></label></div><div data-diff-body>${st === undefined ? LOADING : st === null ? '' : `<p class="boot mono err c-err">没读出来：${esc(st)}。<a href="#" data-diff-retry="1">再试一次</a></p>`}</div>`;
  }
  function openDiff(el) {
    const d = V.cur;
    if (!d || !d.version) return;
    const b = d.version.number,
      a = Math.max(1, b - 1);
    H.openSheet(
      diffShell(a, b),
      diffStep(),
      el ? H.originFrom(el, '回到课题') : { label: '回到课题', view: 'topics', scrollY: $('#topics').scrollTop }
    );
    loadDiff(a, b);
  }
  // 读回来的时候人还停在这张底片上才画（底片的来路是同一步）
  const onDiff = (id) => {
    const st = H.curStep();
    return st && st.kind === 'tp-diff' && st.id === id && !$('#sheet').hidden;
  };
  async function loadDiff(a, b) {
    const id = V.cur && V.cur.topic.id;
    if (!id) return;
    try {
      const r = await API.get(`/research-topics/${id}/diff`, { from: a, to: b });
      if (onDiff(id)) $('#sheet-body [data-diff-body]').innerHTML = diffBody(r);
    } catch (e) {
      if (onDiff(id))
        $('#sheet-body [data-diff-body]').innerHTML =
          `<p class="boot mono err c-err">没读出来：${esc(fail(e))}。<a href="#" data-diff-retry="1">再试一次</a></p>`;
    }
  }
  const noMap = (list) => new Map(list.map((c, i) => [c.id, i + 1]));
  function diffBody(r) {
    const rev = r.revised || [],
      news = r.new || [],
      kept = r.kept || [];
    // 退役的：接口给的是上一版里被悄悄放下说法；目标版就是现在这一版时，再把这一版点名退役的（带着缘由）也列出来
    const named =
      V.cur.version && V.cur.version.number === r.to
        ? V.cur.version.claims.filter((c) => c.disposition === 'retired')
        : [];
    const gone = (r.retired || []).concat(named.filter((c) => !(r.retired || []).some((x) => x.id === c.id)));
    const plain = (c, no, extra) =>
      `<li class="claim" data-dclaim="${esc(c.id)}"><div class="g">${H.GLYPH[EVID_GLYPH[c.evidence_state]] || ''}</div><div><p class="tx">${no ? `<span class="cno">${no}</span>` : ''}${esc(c.text)}</p><div class="m">${chip(c.nature, NATURE[c.nature] || c.nature)}${chip(EVID_GLYPH[c.evidence_state] || 'unverified', EVID[c.evidence_state] || c.evidence_state)}${c.stale ? chip('stale', '过时') : ''}${c.reader_state ? `<span class="did">你${said[c.reader_state] || esc(c.reader_state)}</span>` : ''}</div>${extra || ''}</div></li>`;
    return `<p class="mono" style="font-size:12.5px;color:var(--ink-2)">第 ${r.from} 版 → 第 ${r.to} 版</p>${r.summary ? `<p>${esc(r.summary)}</p>` : ''}
      <h4>新增 · ${news.length}</h4>${news.length ? `<ol class="claims">${news.map((c) => plain(c, null, c.reason ? `<div class="chg"><b>新增</b>${esc(c.reason)}</div>` : '')).join('')}</ol>` : '<p class="mono" style="font-size:12.5px;color:var(--ink-2)">没有新增。</p>'}
      <h4>修订 · ${rev.length}</h4>${rev.length ? `<ol class="claims">${rev.map((c) => plain(c, null, `<div class="chg"><b>修订</b>${esc(c.reason || '')}${c.replaces_text ? `<span class="from">旧说法：<s>${esc(c.replaces_text)}</s></span>` : ''}${c.change && c.change.what ? `<span class="reason">变了什么：${esc(c.change.what)}</span>` : ''}</div>`)).join('')}</ol>` : '<p class="mono" style="font-size:12.5px;color:var(--ink-2)">没有修订。</p>'}
      <h4>退役 · ${gone.length}</h4>${gone.length ? `<ol class="claims">${gone.map((c) => `<li class="claim retired"><div class="g"></div><div><p class="tx">${esc(c.text)}</p>${c.reason ? `<div class="chg"><b>退役</b>${esc(c.reason)}</div>` : '<p class="mono" style="font-size:12.5px;color:var(--ink-2)">接口没有给退役的缘由。</p>'}</div></li>`).join('')}</ol>` : '<p class="mono" style="font-size:12.5px;color:var(--ink-2)">没有退役。</p>'}
      <h4>没变 · ${kept.length}</h4>${kept.length ? `<button class="linkish" data-kept="1">看沿用的 ${kept.length} 条</button><ol class="claims" data-kept-list hidden>${kept.map((c) => plain(c, null, '')).join('')}</ol>` : '<p class="mono" style="font-size:12.5px;color:var(--ink-2)">没有沿用的。</p>'}`;
  }
  // 历史里的一次研究现状 → 它写的那一版（只读，在底片里）
  async function openVersion(n, el) {
    const d = V.cur;
    if (!d) return;
    const step = { kind: 'tp-version', id: d.topic.id + ':' + n, label: `第 ${n} 版` };
    H.openSheet(
      `<div class="k"><span>研究现状</span><span class="en">version</span><span>第 ${n} 版</span></div>${LOADING}`,
      step,
      el ? H.originFrom(el, '回到课题') : { label: '回到课题', view: 'topics', scrollY: $('#topics').scrollTop }
    );
    try {
      const r = await API.get(`/research-topics/${d.topic.id}/versions/${n}`);
      if (H.curStep() !== step || $('#sheet').hidden) return;
      const v = r.version,
        all = v.claims.filter(LIVE),
        retired = v.claims.filter((c) => !LIVE(c)),
        no = noMap(all);
      H.rerenderSheet(`<div class="k"><span>研究现状</span><span class="en">version</span><span>第 ${v.number} 版</span><span>${fmtMD(v.created_at)} · ${TRIGGER[v.trigger] || esc(v.trigger)}</span>${v.model ? `<span>${esc(v.model)}</span>` : ''}${v.total_tokens ? `<span>${nf(v.total_tokens)} token</span>` : ''}</div>
        <h2>${esc(short(d.topic.question, 30))}</h2>${v.summary ? `<p>${esc(v.summary)}</p>` : ''}
        <ol class="claims">${all.map((c) => claimHTML(c, no.get(c.id))).join('')}</ol>
        ${(v.disputes || []).length ? `<h4>争议 · ${(v.disputes || []).length}</h4><ul class="rel">${(v.disputes || []).map((x) => `<li>${esc(x.text)}</li>`).join('')}</ul>` : ''}
        ${(v.open || []).length ? `<h4>未解 · ${(v.open || []).length}</h4><ul class="rel">${(v.open || []).map((x) => `<li>${x.done ? '已解决：' : ''}${esc(x.text)}</li>`).join('')}</ul>` : ''}
        ${retired.length ? `<h4>退役 · ${retired.length}</h4><ol class="claims">${retired.map((c) => retiredHTML(c)).join('')}</ol>` : ''}`);
    } catch (e) {
      if (H.curStep() === step && !$('#sheet').hidden)
        H.rerenderSheet(
          `<p class="boot mono err c-err">没读出来：${esc(fail(e))}。<a href="#" data-ver-retry="${n}">再试一次</a></p>`
        );
    }
  }

  // ── 我的思考 ──────────────────────────────
  function notesHTML(d) {
    const notes = d.notes || [];
    return `<h3 class="sec"><span>我的思考</span><span class="en">yours · ${notes.length} 条</span></h3><p class="rule">机器读它作背景，不作证据。</p>
      ${notes.length ? `<ul class="notes">${notes.map((n) => `<li data-note="${esc(n.id)}"><span>${fmtMD(n.created_at)}</span>${esc(n.text)}<button class="nx mono" data-note-del="${esc(n.id)}" aria-label="删掉这条笔记">删</button></li>`).join('')}</ul>` : '<p class="empty">还没有写下自己的想法。</p>'}
      <form class="editform" data-note-form="1"><textarea name="text" rows="2" placeholder="想到什么，写一句">${esc(ui().noteDraft || '')}</textarea><div class="acts"><button class="btn ghost" type="submit"${V.busy ? ' disabled' : ''}>记下</button></div></form>`;
  }

  // ── 历史 ──────────────────────────────────
  // 历史：这个课题跑过的每一次，新的在上。深挖 / 报告 / 研究现状，日子，状态。进行中的链到任务面板；失败的写接口的原因；完成的研究现状链到它写的那一版
  function runRow(r, d) {
    const topic = d.topic;
    const label = TYPE[r.type] || r.type,
      when = r.started_at || r.created_at,
      open = OPEN(r.status);
    let st = STATUS[r.status] || esc(r.status);
    if (open) st += ' · <button class="linkish" data-follow="' + r.id + '">去任务面板看 →</button>';
    else if (r.status === 'failed') st += `：${esc(r.error || '接口没有给原因')}`;
    else if (r.status === 'completed') st += r.total_tokens ? ` · ${wan(r.total_tokens)} token` : ' · 没记 token';
    const what =
      r.type === 'radar'
        ? r.stats && r.stats.searches != null
          ? `${r.stats.searches} 次检索，读了 ${r.stats.reads == null ? '?' : r.stats.reads} 篇`
          : r.depth
            ? DEPTH[r.depth] || r.depth
            : ''
        : r.type === 'research'
          ? `${DEPTH[r.depth] || r.depth || ''}${r.report_chars ? ` · ${nf(r.report_chars)} 字` : ''}`
          : r.type === 'synthesis'
            ? TRIGGER[r.trigger] || ''
            : '';
    const act =
      r.status !== 'completed'
        ? ''
        : r.type === 'research' && r.has_report
          ? `<a href="#/studio/report/${r.id}" data-back-to="#/topics/${topic.id}" data-back-label="回到课题">读报告 →</a>`
          : r.type === 'radar'
            ? `<button class="linkish" data-dig-result="${r.id}">看结果 →</button>`
            : r.type === 'synthesis'
              ? `<button class="linkish" data-version-run="${r.id}" data-n="${d.version && d.version.run_id === r.id ? d.version.number : ''}">看那一版 →</button>`
              : '';
    return `<li class="${r.status}"><span class="mono">${fmtMD(when)}</span><b>${label}</b><span class="${r.status === 'failed' ? 'fail' : ''}">${st}${what ? ` · ${what}` : ''}${act ? ` ${act}` : ''}</span></li>`;
  }
  const histHTML = (d) =>
    `<h3 class="sec"><span>历史</span><span class="en">every run · ${d.runs.length} 次</span></h3>${d.runs.length ? `<ol class="hist">${d.runs.map((r) => runRow(r, d)).join('')}</ol>` : '<p class="empty">这个课题还没有跑过。</p>'}`;
  // 一次深挖的结果：它写下的摘要、值得看的几条（各带一条资料）。按需读 /runs/{id}
  function openDig(id, el) {
    const step = { kind: 'tp-dig', id, label: '深挖的结果' };
    H.openSheet(
      `<div class="k"><span>深挖</span><span class="en">a dig</span><span>正在读</span></div>${LOADING}`,
      step,
      el ? H.originFrom(el, '回到课题') : { label: '回到课题', view: 'topics', scrollY: $('#topics').scrollTop }
    );
    API.get('/runs/' + id).then(
      (r) => {
        if (H.curStep() !== step || $('#sheet').hidden) return;
        const res = r.result || {},
          hl = res.highlights || [],
          ins = res.insights || [];
        const title = (x) => {
          const it = D.items[x.item_id] || D.item_index[x.item_id];
          return it ? it.title : '';
        };
        H.rerenderSheet(`<div class="k"><span>深挖</span><span class="en">a dig</span><span>${fmtMD(r.finished_at || r.started_at)}</span><span>${STATUS[r.status] || esc(r.status)}</span>${r.total_tokens ? `<span>${nf(r.total_tokens)} token</span>` : ''}${r.stats && r.stats.searches != null ? `<span>${r.stats.searches} 次检索，读了 ${r.stats.reads == null ? '?' : r.stats.reads} 篇</span>` : ''}</div>
        <h2>${esc(r.headline || short(r.question || '', 40))}</h2>
        ${
          r.digest
            ? String(r.digest)
                .split(/\n{2,}/)
                .map((p) => `<p>${esc(p)}</p>`)
                .join('')
            : '<p class="mono" style="font-size:12.5px;color:var(--ink-2)">这一次没有写下摘要。</p>'
        }
        ${hl.length ? `<h4>值得看 · ${hl.length}</h4><ul class="rel">${hl.map((x) => `<li><button class="linkish" data-item="${esc(x.item_id)}">${esc(short(title(x) || x.why, 60))}</button><i>${esc(x.why || '')}</i></li>`).join('')}</ul>` : ''}
        ${Array.isArray(ins) && ins.length ? `<h4>洞察 · ${ins.length}</h4><ul class="rel">${ins.map((x) => `<li>${esc(typeof x === 'string' ? x : (x && x.text) || JSON.stringify(x))}</li>`).join('')}</ul>` : ''}
        ${(res.gaps || []).length ? `<h4>没找够的</h4><ul class="rel">${res.gaps.map((x) => `<li>${esc(typeof x === 'string' ? x : (x && (x.text || x.question || x.gap)) || JSON.stringify(x))}</li>`).join('')}</ul>` : ''}`);
      },
      (err) => {
        if (H.curStep() === step && !$('#sheet').hidden)
          H.rerenderSheet(
            `<p class="boot mono err c-err">没读出来：${esc(fail(err))}。<a href="#" data-dig-retry="${esc(id)}">再试一次</a></p>`
          );
      }
    );
  }
  async function openRunVersion(id, n, el) {
    if (!n) {
      try {
        const r = await API.get('/runs/' + id);
        n = r && r.result && r.result.number;
      } catch (e) {
        n = 0;
      }
    }
    if (!n) {
      toast('这一次研究现状没有写成版本。');
      return;
    }
    openVersion(+n, el);
  }

  // ── 关联的卡片 ────────────────────────────
  function cardsHTML(d) {
    const cards = d.cards || [];
    return `<h3 class="sec"><span>关联的卡片</span><span class="en">on the tree · ${cards.length} 张</span></h3>
      <div class="chips edit tpcards">${cards.map((c) => `<span class="chip" data-card-link="${esc(c.id)}"><a href="#/lib/card/${esc(c.id)}">${esc(c.name)}</a><i>${esc((c.path || []).slice(-2).join(' › '))} · ${c.points || 0} 条${c.added_by === 'machine' ? ' · 机器关联的' : ''}</i><button data-unlink="${esc(c.id)}" aria-label="不再关联 ${esc(c.name)}">×</button></span>`).join('')}<button class="chip go" data-card-search="1">关联一张卡 →</button></div>
      ${cards.length ? '' : '<p class="empty">还没有关联的卡。</p>'}`;
  }
  function setCards(cards) {
    const d = V.cur;
    if (!d) return;
    d.cards = cards || [];
    d.topic.cards = d.cards.length;
    remember(d.topic);
  }
  // 关联一张卡：底片里找（接口按名字找树上在用的卡），点一条就关联上
  function openCardSearch(el) {
    const d = V.cur;
    if (!d) return;
    const step = { kind: 'tp-cards', id: d.topic.id, label: '关联一张卡' };
    H.openSheet(
      `<div class="k"><span>关联一张卡</span><span class="en">a card</span><span>${esc(short(d.topic.question, 26))}</span></div><input class="sinkq" type="text" data-card-q="1" placeholder="找一张卡：名字的一部分" autocomplete="off" aria-label="找一张卡"><div class="hits" data-card-hits="1"><p class="mono" style="font-size:12.5px;color:var(--ink-2)">打几个字，接口在知识树上找。</p></div>`,
      step,
      el ? H.originFrom(el, '回到课题') : { label: '回到课题', view: 'topics', scrollY: $('#topics').scrollTop }
    );
    const inp = $('#sheet-body [data-card-q]');
    if (inp) inp.focus();
  }
  let cardT = 0;
  async function searchCards(q) {
    const d = V.cur,
      step = H.curStep();
    if (!d || !step || step.kind !== 'tp-cards') return;
    const host = $('#sheet-body [data-card-hits]');
    if (!host) return;
    if (!q) {
      host.innerHTML = '<p class="mono" style="font-size:12.5px;color:var(--ink-2)">打几个字，接口在知识树上找。</p>';
      return;
    }
    try {
      const r = await API.get(`/research-topics/${d.topic.id}/card-search`, { q });
      if (H.curStep() !== step || $('#sheet').hidden || !host.isConnected) return;
      const rows = r.cards || [];
      host.innerHTML =
        rows
          .map(
            (c) =>
              `<button data-card-pick="${esc(c.id)}" ${c.linked ? 'disabled' : ''}><span>${esc(c.name)}${c.linked ? ' · 已经关联了' : ''}</span><i>${esc((c.path || []).slice(-2).join(' › '))} · ${c.points || 0} 条${c.card_kind_label ? ' · ' + esc(c.card_kind_label) : ''}</i></button>`
          )
          .join('') || '<p class="mono" style="font-size:12.5px;color:var(--ink-2)">树上没有名字对得上的卡。</p>';
    } catch (e) {
      if (host.isConnected) host.innerHTML = `<p class="boot mono err c-err">没读出来：${esc(fail(e))}。</p>`;
    }
  }
  async function linkCard(id) {
    const d = V.cur;
    if (!d || V.busy) return;
    V.busy = true;
    try {
      const r = await API.send('POST', `/research-topics/${d.topic.id}/cards`, { node_id: id });
      H.closeSheet();
      setCards(r.cards || []);
      repaint();
      const c = (r.cards || []).find((x) => x.id === id);
      H.paths.done(`关联了「${c ? c.name : '一张卡'}」。`, '#/lib/card/' + id, '去看这张卡 →');
    } catch (e) {
      toast(`没关联上：${fail(e)}`);
    }
    V.busy = false;
  }
  async function unlinkCard(id) {
    const d = V.cur;
    if (!d || V.busy) return;
    V.busy = true;
    try {
      const r = await API.send('DELETE', `/research-topics/${d.topic.id}/cards/${id}`);
      const c = (d.cards || []).find((x) => x.id === id);
      setCards(r.cards || []);
      repaint();
      toast(`不再关联「${c ? short(c.name, 24) : '这张卡'}」了。`);
    } catch (e) {
      toast(`没取消：${fail(e)}`);
    }
    V.busy = false;
  }

  // ── 成果 ──────────────────────────────────
  function reportsHTML(d) {
    const reps = d.runs.filter((r) => r.type === 'research' && r.status === 'completed' && r.has_report);
    const ST = H.studio;
    return `<h3 class="sec"><span>成果</span><span class="en">reports · ${reps.length} 份</span></h3>
      ${
        reps.length
          ? `<ol class="reps">${reps
              .map((r) => {
                const rep = ST && ST.REPORTS.find((x) => x.id === r.id);
                const title = rep ? ST.titleOf(rep) : r.question;
                return `<li><b>${esc(short(title, 60))}</b><span class="mono">${DEPTH[r.depth] || esc(r.depth || '')} · ${fmtMD(r.finished_at)} · ${nf(r.report_chars)} 字${r.total_tokens ? ' · ' + wan(r.total_tokens) + ' token' : ''}</span><a class="mono" href="#/studio/report/${r.id}" data-back-to="#/topics/${d.topic.id}" data-back-label="回到课题">在成果里读 →</a></li>`;
              })
              .join('')}</ol>`
          : '<p class="empty">这个课题还没有报告。写一份报告会出现在这里。</p>'
      }`;
  }
  function endHTML(t) {
    const archived = t.status === 'archived';
    return `<div class="acts"><button class="btn" data-archive="${archived ? 'tracking' : 'archived'}">${archived ? '恢复' : '归档'}</button></div>`;
  }
  async function archive(to) {
    const d = V.cur;
    if (!d || V.busy) return;
    V.busy = true;
    try {
      const r = await API.send('PATCH', '/research-topics/' + d.topic.id, { status: to });
      d.topic = Object.assign({}, d.topic, r.topic || {});
      remember(d.topic);
      repaint();
      H.paths.done(
        to === 'archived' ? '归档了。它还在，只是不再跟着跑。' : '恢复了，接着跟踪。',
        '#/topics',
        '去课题列表 →'
      );
    } catch (e) {
      toast(`没改成：${fail(e)}`);
    }
    V.busy = false;
  }

  // ── 看着任务 ──────────────────────────────
  // 页面开着、这个课题有任务在排队或跑：每 5 秒重读一遍。都结束了再安静地看两次（深挖、报告完成以后接口才排研究现状），然后停；
  // 版本号涨了给一行去向，点了滚到研究现状。换了页、走了，就不看了
  const W = { id: '', timer: 0, busy: false, quiet: 0, version: 0 };
  const sig = (d) =>
    JSON.stringify([
      d.topic.status,
      d.topic.updated_at,
      d.topic.cards,
      d.topic.runs,
      d.version && d.version.id,
      d.version && d.version.number,
      ((d.version && d.version.claims) || []).map((c) => c.id + c.reader_state + c.reader_text).join(),
      ((d.version && d.version.open) || []).map((o) => !!o.done).join(),
      (d.runs || []).map((r) => r.id + r.status).join(),
    ]);
  function watch(id) {
    if (!id) return;
    const fresh = W.id !== id;
    if (fresh) {
      W.id = id;
      W.version = V.cur && V.cur.topic.id === id && V.cur.version ? V.cur.version.number : 0;
      W.quiet = 0;
    }
    if (!W.timer) {
      W.timer = setInterval(tickWatch, 5000);
      if (fresh) tickWatch();
    }
  }
  function stopWatch() {
    clearInterval(W.timer);
    W.timer = 0;
    W.id = '';
  }
  async function tickWatch() {
    const id = W.id;
    if (!id || W.busy) return;
    if (!onPage(id) || !V.cur || V.cur.topic.id !== id) {
      stopWatch();
      return;
    }
    W.busy = true;
    try {
      const d = await API.get('/research-topics/' + id);
      if (W.id !== id || !onPage(id)) {
        W.busy = false;
        return;
      }
      const before = sig(V.cur);
      V.cur = d;
      if (sig(d) !== before) {
        paintPage(false);
        afterPaint();
      }
      if ((d.runs || []).some((r) => OPEN(r.status))) W.quiet = 0;
      else if (++W.quiet >= 2) {
        stopWatch();
        const n = d.version ? d.version.number : 0;
        if (n > W.version) {
          W.version = n;
          H.paths.done(`研究现状更新到第 ${n} 版。`, '#/topics/' + id, '看研究现状 →');
        }
      }
    } catch (e) {
      /* 这一次没读到，下一次再看 */
    }
    W.busy = false;
  }
  function toResearch() {
    const r = $('#topics #research');
    if (!r) return;
    const host = $('#topics');
    host.scrollTop = r.getBoundingClientRect().top - host.getBoundingClientRect().top + host.scrollTop - 70;
  } // 70：顶栏 46 像素下面

  // ── 任务 ──────────────────────────────────
  // 页面上的三个动词都先给确认底片（paths.js 的 topicJob：写清楚跑什么、上几次花了多少），点了开始才排队。after：底片关了又没开始时要做的事。
  // 开始了就开始看着（历史里的那行写进行中）
  function job(kind, after) {
    const d = V.cur;
    if (!d || !H.paths) return;
    H.paths.topicJob({ kind, topic: d.topic, back: '回到课题', after, onStart: () => watch(d.topic.id) });
  }

  // ── 别的模块叫的 ──────────────────────────
  // show：打开一个课题的页（跟一跟、存为课题以后）。opts.job 是到了页上要开的确认底片 { kind, after }
  function show(id, opts) {
    V.pending = opts && opts.job ? opts.job : null;
    if (onPage(id)) renderPage(id, true);
    else location.hash = '#/topics/' + id;
  }
  // 任务结束了（boot.js 的 refreshRuns 叫；common.js 的 followRun 结束时）：人在课题的哪一页就重读哪一页。这里不加轮询，课题页自己看着（watch）
  let rerunT = 0;
  function runsChanged() {
    if ($('#topics').hidden) return;
    clearTimeout(rerunT);
    rerunT = setTimeout(() => {
      if (/^#\/topics\/./.test(location.hash || '')) {
        if (V.cur) refresh();
      } else if (onList()) renderList(false);
    }, 400);
  }

  // ── 事件 ──────────────────────────────────
  const sheetOrigin = (el) =>
    el ? H.originFrom(el, '回到课题') : { label: '回到课题', view: 'topics', scrollY: $('#topics').scrollTop };
  document.addEventListener('click', (e) => {
    const t = e.target;
    let el;
    if (
      (el = t.closest('#doneline a[data-done-go]')) &&
      V.cur &&
      el.getAttribute('href') === '#/topics/' + V.cur.topic.id
    ) {
      e.preventDefault();
      toResearch();
      return;
    }
    if ((el = t.closest('[data-form-toggle]'))) {
      e.preventDefault();
      const k = el.dataset.formToggle;
      V.form = V.form === k ? '' : k;
      renderList(false);
      return;
    }
    if ((el = t.closest('[data-form-close]'))) {
      e.preventDefault();
      V.form = '';
      V.draft = { quick: '', q: '', why: '', dig: false };
      renderList(false);
      return;
    }
    if ((el = t.closest('#topics [data-tp-latest]')) && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
      latestId = el.dataset.tpLatest;
      return;
    }
    if (t.closest('#topics [data-tp-note]')) {
      navigateTopic($('#topics [data-open-form] input') || $('#topics [data-note-form] textarea'));
      return;
    }
    if ((el = t.closest('#topics [data-tp-turn]'))) {
      const v = V.cur.version,
        list = changes(v);
      const i = Math.max(
        0,
        list.findIndex((c) => c.id === ui().revision)
      );
      const next = (i + Number(el.dataset.tpTurn) + list.length) % list.length;
      ui().revision = list[next].id;
      $('#topics .tp-pages span').textContent = `${next + 1} / ${list.length}`;
      $('#topics .tp-text').innerHTML = proofText(v, list);
      return;
    }
    if ((el = t.closest('[data-job]'))) {
      e.preventDefault();
      job(el.dataset.job);
      return;
    }
    if ((el = t.closest('[data-ev]'))) {
      e.preventDefault();
      openEvidence(el.dataset.ev, el.dataset.evN, el);
      return;
    }
    if ((el = t.closest('[data-say]'))) {
      e.preventDefault();
      const c = (V.cur.version.claims || []).find((x) => x.id === el.dataset.claim);
      if (!c) return;
      if (el.dataset.say === 'correct') {
        V.ui.correct = c.id;
        V.ui.correctText = c.reader_text || c.text;
        repaint();
      } else say(c, el.dataset.say);
      return;
    }
    if ((el = t.closest('[data-say-x]'))) {
      e.preventDefault();
      V.ui.correct = '';
      V.ui.correctText = '';
      repaint();
      return;
    }
    if ((el = t.closest('[data-rejected-toggle]'))) {
      e.preventDefault();
      const u = ui();
      u.rejected = !u.rejected;
      repaint();
      return;
    }
    // 争议里引的编号：滚到那一条。它收在「你驳回过的」里的话，先把那一组展开
    if ((el = t.closest('[data-goto-claim]'))) {
      e.preventDefault();
      const id = el.dataset.gotoClaim,
        c0 = document.getElementById('claim-' + id);
      if (!c0) return;
      if (c0.closest('[hidden]')) {
        ui().rejected = true;
        repaint();
      }
      const c = document.getElementById('claim-' + id);
      if (!c) return;
      c.tabIndex = -1;
      navigateTopic(c);
      c.classList.add('flash');
      setTimeout(() => c.classList.remove('flash'), 1600);
      return;
    }
    if ((el = t.closest('[data-open-done]'))) {
      e.preventDefault();
      const d = V.cur;
      if (!d || !d.version || V.busy) return;
      V.busy = true;
      API.send('PATCH', `/research-topics/${d.topic.id}/open/${el.dataset.openDone}`, {
        done: el.dataset.to === '1',
      }).then(
        (r) => {
          V.busy = false;
          d.version.open = r.open || d.version.open;
          repaint();
        },
        (err) => {
          V.busy = false;
          toast(`没记下：${fail(err)}`);
        }
      );
      return;
    }
    if ((el = t.closest('[data-note-del]'))) {
      e.preventDefault();
      const d = V.cur;
      if (!d || V.busy) return;
      V.busy = true;
      const n = (d.notes || []).find((x) => x.id === el.dataset.noteDel);
      API.send('DELETE', `/research-topics/${d.topic.id}/notes/${el.dataset.noteDel}`).then(
        (r) => {
          V.busy = false;
          d.notes = r.notes || [];
          repaint();
          toast(n ? `删掉了「${short(n.text, 18)}」。` : '删掉了。');
        },
        (err) => {
          V.busy = false;
          toast(`没删掉：${fail(err)}`);
        }
      );
      return;
    }
    if ((el = t.closest('[data-follow]'))) {
      e.preventDefault();
      if (H.common && H.common.followRun) H.common.followRun(el.dataset.follow);
      if (V.cur) watch(V.cur.topic.id);
      return;
    }
    if ((el = t.closest('[data-dig-result]'))) {
      e.preventDefault();
      openDig(el.dataset.digResult, el);
      return;
    }
    if ((el = t.closest('[data-dig-retry]'))) {
      e.preventDefault();
      openDig(el.dataset.digRetry, null);
      return;
    }
    if ((el = t.closest('[data-version-run]'))) {
      e.preventDefault();
      openRunVersion(el.dataset.versionRun, el.dataset.n ? +el.dataset.n : 0, el);
      return;
    }
    if ((el = t.closest('[data-ver-retry]'))) {
      e.preventDefault();
      openVersion(+el.dataset.verRetry, null);
      return;
    }
    if ((el = t.closest('[data-unlink]'))) {
      e.preventDefault();
      unlinkCard(el.dataset.unlink);
      return;
    }
    if ((el = t.closest('[data-card-search]'))) {
      e.preventDefault();
      openCardSearch(el);
      return;
    }
    if ((el = t.closest('[data-card-pick]'))) {
      e.preventDefault();
      linkCard(el.dataset.cardPick);
      return;
    }
    if ((el = t.closest('[data-diff-open]'))) {
      e.preventDefault();
      openDiff(el);
      return;
    }
    if ((el = t.closest('[data-diff-retry]'))) {
      e.preventDefault();
      const b = $('#sheet-body');
      if (b) {
        const f = b.querySelector('[data-diff-from]'),
          g = b.querySelector('[data-diff-to]');
        $('#sheet-body [data-diff-body]').innerHTML = LOADING;
        loadDiff(+(f && f.value), +(g && g.value));
      }
      return;
    }
    if ((el = t.closest('[data-kept]'))) {
      e.preventDefault();
      const list = $('#sheet-body [data-kept-list]');
      if (list) {
        list.hidden = !list.hidden;
        el.textContent = list.hidden ? el.textContent.replace('收起', '看') : el.textContent.replace('看', '收起');
      }
      return;
    }
    if ((el = t.closest('[data-archive]'))) {
      e.preventDefault();
      archive(el.dataset.archive);
      return;
    }
  });
  document.addEventListener('change', (e) => {
    const t = e.target;
    if (!t.matches || !t.matches('#sheet-body [data-diff-from], #sheet-body [data-diff-to]')) return;
    const a = $('#sheet-body [data-diff-from]'),
      b = $('#sheet-body [data-diff-to]');
    if (!a || !b) return;
    $('#sheet-body [data-diff-body]').innerHTML = LOADING;
    loadDiff(+a.value, +b.value);
  });
  document.addEventListener('input', (e) => {
    const t = e.target;
    if (!t.matches) return;
    if (t.matches('.fnew[data-form="quick"] input[name=q]')) V.draft.quick = t.value;
    else if (t.matches('.fnew[data-form="new"] [name=q]')) V.draft.q = t.value;
    else if (t.matches('.fnew[data-form="new"] [name=why]')) V.draft.why = t.value;
    else if (t.matches('[data-say-form] textarea')) {
      V.ui.correctText = t.value;
    } else if (t.matches('[data-open-form] input')) V.ui.openDraft = t.value;
    else if (t.matches('[data-note-form] textarea')) V.ui.noteDraft = t.value;
    else if (t.matches('#sheet-body [data-card-q]')) {
      clearTimeout(cardT);
      const q = t.value.trim();
      cardT = setTimeout(() => searchCards(q), 220);
    }
  });
  document.addEventListener('change', (e) => {
    const t = e.target;
    if (t.matches && t.matches('.fnew[data-form="new"] [name=dig]')) V.draft.dig = t.checked;
  });
  document.addEventListener('submit', (e) => {
    const f = e.target;
    if (
      !f.classList ||
      (!f.classList.contains('fnew') && !f.dataset.openForm && !f.dataset.noteForm && !f.dataset.sayForm)
    )
      return;
    if (f.dataset.saveTopic) return; // 成果里「存为课题」的表单归 studio.js
    e.preventDefault();
    const v = (n) => (f.querySelector(`[name="${n}"]`) || {}).value || '';
    if (f.dataset.form === 'quick') {
      const q = v('q').trim();
      if (!q) {
        toast('先写要研究的问题。');
        return;
      } // 空着点提交，要说话
      if (H.paths)
        H.paths.startResearch({
          q,
          depth: 'quick',
          why: '从课题列表的快速研究表单来。',
          from: f.querySelector('[type=submit]'),
          back: '回到课题列表',
          after: () => {
            V.form = '';
            V.draft.quick = '';
            rerender();
          },
        });
      return;
    }
    if (f.dataset.form === 'new') {
      createTopic(f);
      return;
    }
    if (f.dataset.openForm) {
      const d = V.cur,
        text = v('text').trim();
      if (!d || !d.version || V.busy) return;
      if (!text) {
        toast('先写这个问题。');
        return;
      }
      V.busy = true;
      API.send('POST', `/research-topics/${d.topic.id}/open`, { text }).then(
        (r) => {
          V.busy = false;
          d.version.open = r.open || d.version.open;
          ui().openDraft = '';
          repaint();
          toast('记下了这个未解的问题。');
        },
        (err) => {
          V.busy = false;
          toast(`没记下：${fail(err)}`);
        }
      );
      return;
    }
    if (f.dataset.noteForm) {
      const d = V.cur,
        text = v('text').trim();
      if (!d || V.busy) return;
      if (!text) {
        toast('先写一句想法。');
        return;
      }
      V.busy = true;
      API.send('POST', `/research-topics/${d.topic.id}/notes`, { text }).then(
        (r) => {
          V.busy = false;
          d.notes = r.notes || [];
          V.ui.noteDraft = '';
          repaint();
          toast('记下了。');
        },
        (err) => {
          V.busy = false;
          toast(`没记下：${fail(err)}`);
        }
      );
      return;
    }
    if (f.dataset.sayForm) {
      const c = (V.cur.version.claims || []).find((x) => x.id === f.dataset.sayForm),
        text = v('text').trim();
      if (!c) return;
      if (!text) {
        toast('修正要写下你的说法。');
        return;
      }
      say(c, 'corrected', text);
      return;
    }
  });
  // 新建课题：建好去课题页。勾了先深挖一期的，到了页上给深挖的确认底片（估花多少要课题先存在）
  async function createTopic(f) {
    if (V.busy) return;
    const q = vOf(f, 'q').trim(),
      why = vOf(f, 'why').trim(),
      dig = !!(f.querySelector('[name=dig]') || {}).checked;
    if (!q) {
      toast('先写课题要跟的问题。');
      return;
    }
    V.busy = true;
    const b = f.querySelector('[type=submit]');
    if (b) {
      b.disabled = true;
      b.textContent = '正在建…';
    }
    try {
      const r = await API.send('POST', '/research-topics', { question: q, why });
      const t = r.topic;
      if (!t || !t.id) throw new Error('接口没有给课题的编号');
      remember(t);
      V.busy = false;
      V.form = '';
      V.draft = { quick: '', q: '', why: '', dig: false };
      const line = () =>
        H.paths.done(
          `课题「${short(t.question, 16)}」建好了。它是空的，先深挖一期才有研究现状。`,
          '#/topics/' + t.id,
          '在课题页看 →'
        );
      if (dig) show(t.id, { job: { kind: 'dig', after: line } });
      else {
        line();
        show(t.id);
      }
    } catch (e) {
      V.busy = false;
      toast(`没建成：${fail(e)}`);
      if (onList()) renderList(false);
    }
  }
  const vOf = (f, n) => (f.querySelector(`[name="${n}"]`) || {}).value || '';

  window.addEventListener('hashchange', route);
  H.topics = {
    route,
    leave,
    esc: escKey,
    list: V.list,
    byId,
    show,
    openForm,
    rerender,
    runsChanged,
    watch,
    stopWatch,
    current: () => V.cur,
    read: readList,
  };
  route();
  readList().catch(() => {}); // 搜索面板、成果要认得课题，启动时先读一遍名单
})();
