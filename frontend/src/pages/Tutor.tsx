import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { ItemList } from "../components/ItemCard";
import { focusSection, Interlude, SectionHead } from "../components/Layout";
import { FIGURES } from "../components/Stardust";
import { PageHero } from "../components/PageHero";
import { Banner, Btn, Empty, Icon, Panel, Skeleton } from "../components/ui";
import { useReveal } from "../motion/useReveal";
import { navigate } from "../router";
import { useApp } from "../store";
import type { Item } from "../types";

const KINDS: [string[], string][] = [[["paper"], "论文"], [["blog", "news"], "文章"], [["repo", "model"], "项目与模型"], [[], "全部"]];

/** Entry point to the tutor: pick something collected, then have it explained and discussed. */
export function Tutor() {
  const { status } = useApp();
  const scope = useRef<HTMLElement>(null);
  const [kind, setKind] = useState(0);
  const [q, setQ] = useState("");
  const [items, setItems] = useState<Item[] | null>(null);
  const [total, setTotal] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void api
        .items({ q, source_type: KINDS[kind][0], sort: "attention", page_size: 30 })
        .then((list) => {
          if (cancelled) return;
          setItems(list.items);
          setTotal(list.total);
        })
        .catch(() => undefined);
    }, 250);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [kind, q]);

  useReveal(scope, [items]);

  return (
    <main className="page-root" ref={scope}>
      <PageHero
        index="06"
        en="Tutor"
        title="技术讲解"
        subtitle="Tutor"
        line="针对已收录的论文、文章和项目，讲解背景、原理、架构、创新点与局限，并围绕这份资料继续追问。"
        action={
          <Btn variant="primary" size="large" icon="search" onClick={() => focusSection("tutor-search")}>
            找一份资料
          </Btn>
        }
        scene="ripples"
      />

      <div className="page-inner">
        {status?.demo_mode && (
          <Banner tone="warn">
            演示模式只能整理资料要点和知识库中的关联，不会讲解原理，也无法基于资料回答问题。<a href="#/preferences">配置模型后可使用完整功能</a>
          </Banner>
        )}

        <div className="toolbar" data-reveal>
          <Btn variant="ghost" icon="arrow" onClick={() => navigate("/radar")}>
            先去检索资料
          </Btn>
          <Btn icon="arrow" onClick={() => navigate("/research")}>
            做一次深度研究
          </Btn>
        </div>

        <section className="sec tutor-pick">
          <label className="search-lg" id="tutor-search" data-reveal>
            <Icon name="search" />
            <input
              className="input bare xl"
              placeholder="在知识库中找一份资料…"
              aria-label="在知识库中搜索"
              value={q}
              onChange={(event) => setQ(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Escape") setQ("");
              }}
            />
            <kbd className="mono">{items === null ? "…" : `${total} 条`}</kbd>
          </label>
          <div className="chips" data-reveal>
            {KINDS.map(([_, label], index) => (
              <button key={label} type="button" className={`chip ${kind === index ? "active" : ""}`} onClick={() => setKind(index)}>
                {label}
              </button>
            ))}
          </div>

          <div className="grid12">
            <div className="col-9">
              <SectionHead idx="01" title="选一份资料开始" hint="点击条目查看解读；在详情里切换到「技术讲解」生成讲解，或到「对话」继续提问" />
              {items === null ? (
                <Skeleton title lines={4} />
              ) : items.length === 0 ? (
                <Empty title="知识库里还没有可讲解的资料" actions={<Btn variant="primary" onClick={() => navigate("/radar")}>去热点雷达检索</Btn>}>
                  先做一次扫描或研究，收录一些论文、文章或项目，再回来让 AI 逐篇讲解。
                </Empty>
              ) : (
                <>
                  <ItemList items={items} />
                  {total > items.length && (
                    <div className="row" style={{ marginTop: 24 }}>
                      <Btn size="small" variant="ghost" icon="arrow" onClick={() => navigate("/library")}>
                        在知识库中查看全部 {total} 条
                      </Btn>
                    </div>
                  )}
                </>
              )}
            </div>
            <aside className="col-3 col-push">
              <div className="sticky-col">
                <Panel title="可以怎么问" idx="?" reveal flush>
                  <ul className="plain-list secondary">
                    <li>这项技术与已有方案（例如 LangGraph）有什么区别？</li>
                    <li>能否结合一个具体场景解释？</li>
                    <li>它解决了 Agent 的哪个核心问题？</li>
                    <li>这种架构适合企业级应用吗？</li>
                    <li>如果要自己实现，应该如何设计？</li>
                  </ul>
                </Panel>
                <Panel title="回答的依据" idx="!" reveal flush>
                  <ul className="plain-list secondary">
                    <li>优先使用这份资料的全文或摘要，以及知识库中的相关条目。</li>
                    <li>需要时才会检索外部网页，并说明这是外部检索的结果。</li>
                    <li>来自模型一般知识、而非已收录资料的内容会明确标注。</li>
                    <li>每个回答附有可点开的引用来源。</li>
                  </ul>
                </Panel>
              </div>
            </aside>
          </div>
        </section>

        <Interlude figure={FIGURES.tutor} note="超出资料范围的部分会明确说明。" />
      </div>
    </main>
  );
}
