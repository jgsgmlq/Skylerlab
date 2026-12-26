import { Component, useEffect, useRef, useState, type AnimationEvent, type ComponentType, type ReactNode } from "react";
import { AnimatePresence, useReducedMotion } from "motion/react";
import { Atmosphere } from "./components/Atmosphere";
import { Brand } from "./components/Brand";
import { CardDetail } from "./components/CardDetail";
import { CaseDetail } from "./components/CaseDetail";
import { CommandPalette } from "./components/CommandPalette";
import { Cursor } from "./components/Cursor";
import { DocDetail } from "./components/DocDetail";
import { ItemDetail } from "./components/ItemDetail";
import { ReportDetail } from "./components/ReportDetail";
import { SlideDetail } from "./components/SlideDetail";
import { StatusDock } from "./components/StatusDock";
import { Btn, Icon, Toasts } from "./components/ui";
import { useGlare } from "./motion/useGlare";
import { useOrigin } from "./motion/origin";
import { NAV } from "./nav";
import { AgentRadar } from "./pages/AgentRadar";
import { Dashboard } from "./pages/Dashboard";
import { Knowledge } from "./pages/Knowledge";
import { Library } from "./pages/Library";
import { Preferences } from "./pages/Preferences";
import { Radar } from "./pages/Radar";
import { Research } from "./pages/Research";
import { Slides } from "./pages/Slides";
import { Tutor } from "./pages/Tutor";
import { isOverlay, navigate, useRoute } from "./router";
import { useApp } from "./store";

const PAGES: Record<string, ComponentType> = {
  "/": Dashboard,
  "/radar": Radar,
  "/agent": AgentRadar,
  "/research": Research,
  "/slides": Slides,
  "/tutor": Tutor,
  "/library": Library,
  "/kb": Knowledge,
  "/preferences": Preferences,
};

// #/item/<id> is an overlay; these remember the page underneath so closing it goes back.
let lastPage = "/";
let lastAddress = "#/";

class ErrorBoundary extends Component<{ children: ReactNode }, { error: string | null }> {
  state = { error: null as string | null };

  static getDerivedStateFromError(error: unknown) {
    return { error: error instanceof Error ? error.message : String(error) };
  }

  render() {
    if (this.state.error) {
      return (
        <main className="page-root">
          <div className="empty" style={{ margin: "160px auto 80px" }}>
            <h3>页面出错了</h3>
            <p>{this.state.error}</p>
            <div className="row">
              <Btn onClick={() => this.setState({ error: null })}>重试</Btn>
              <Btn variant="primary" onClick={() => navigate("/")}>
                回到概览
              </Btn>
            </div>
          </div>
        </main>
      );
    }
    return this.props.children;
  }
}

/** The brand and the ⌘K trigger step aside while the reader moves down, and come back on the way up. */
function useHideOnScroll() {
  const [hidden, setHidden] = useState(false);
  useEffect(() => {
    let last = window.scrollY;
    let frame = 0;
    let current = false;
    const update = () => {
      frame = 0;
      const y = window.scrollY;
      const next = y <= 220 || y < last - 2 ? false : y > last + 2 ? true : current;
      last = y;
      if (next !== current) {
        current = next;
        setHidden(next);
      }
    };
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      cancelAnimationFrame(frame);
    };
  }, []);
  return hidden;
}

/** A hairline of light down the right margin that lengthens with the page, its tip at the reading line. */
function ScrollBeam() {
  const line = useRef<HTMLSpanElement>(null);
  const dot = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      const max = document.documentElement.scrollHeight - window.innerHeight;
      const progress = max > 0 ? Math.min(1, window.scrollY / max) : 0;
      if (line.current) line.current.style.transform = `scaleY(${progress.toFixed(4)})`;
      if (dot.current) dot.current.style.transform = `translate3d(0, ${(progress * 100).toFixed(3)}vh, 0)`;
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    update();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, []);
  return (
    <div className="beam" aria-hidden="true">
      <span className="beam-line" ref={line} />
      <span className="beam-dot" ref={dot} />
    </div>
  );
}

/** The frost over a change of page: `covering` rises from the bottom edge over the old page, `melting` runs down off the new one. */
type Veil = "melting" | "covering";

export function App() {
  const route = useRoute();
  const { theme } = useApp();
  const [palette, setPalette] = useState(false);
  const chromeHidden = useHideOnScroll();
  useGlare();
  useOrigin();

  const overlay = isOverlay(route);
  if (!overlay) {
    lastPage = route.path;
    lastAddress = `#${route.path}${route.query.toString() ? `?${route.query}` : ""}`;
  }
  const itemId = overlay && route.segments[0] === "item" ? (route.segments[1] ?? null) : null;
  const reportId = overlay && route.segments[0] === "report" ? (route.segments[1] ?? null) : null;
  const slideId = overlay && route.segments[0] === "slide" ? (route.segments[1] ?? null) : null;
  const cardId = overlay && route.segments[0] === "card" ? (route.segments[1] ?? null) : null;
  const caseId = overlay && route.segments[0] === "case" ? (route.segments[1] ?? null) : null;
  const docId = overlay && route.segments[0] === "doc" ? (route.segments[1] ?? null) : null;

  // A page changes under cover. Frost comes up over the old page; when it covers everything, the page is swapped
  // and scrolled to its top; then the frost melts down over the new one. Neither page is seen moving.
  const reduce = useReducedMotion();
  const [shown, setShown] = useState(lastPage);
  const [veil, setVeil] = useState<Veil>("melting");
  const waiting = shown !== lastPage;
  // The page on screen follows `shown`, not the address: a new page is only mounted once the frost covers it.
  const Page = PAGES[shown] ?? Dashboard;
  useEffect(() => {
    if (!waiting) return;
    if (reduce) {
      window.scrollTo({ top: 0 });
      setShown(lastPage);
    } else setVeil("covering");
  }, [waiting, lastPage, reduce]);
  const onVeilEnd = (event: AnimationEvent<HTMLDivElement>) => {
    if (veil !== "covering" || !event.animationName.startsWith("veil-in")) return;
    window.scrollTo({ top: 0 });
    setShown(lastPage);
    setVeil("melting");
  };

  // ⌘K opens the palette from anywhere; 1–9 jump straight to a module when not typing.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPalette((open) => !open);
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest?.("input,textarea,select,[contenteditable=true]")) return;
      const digit = Number(event.key);
      if (digit >= 1 && digit <= NAV.length) navigate(NAV[digit - 1].path);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="app">
      <Atmosphere theme={theme} />
      <ScrollBeam />

      <header className={`chrome ${chromeHidden && !palette ? "hidden" : ""}`}>
        <Brand />
        <div className="chrome-tools">
          <button type="button" className="cmdk" onClick={() => setPalette(true)} aria-label="打开命令面板（⌘K）" title="命令面板 ⌘K">
            <Icon name="command" />
            <span className="mono">K</span>
            <span className="cmdk-label">切换模块</span>
          </button>
        </div>
      </header>

      <div className="page" key={shown}>
        <ErrorBoundary key={shown}>
          <Page />
        </ErrorBoundary>
      </div>

      {/* one element for both moves: its class says which way the frost goes */}
      <div className={`veil ${veil}`} aria-hidden="true" onAnimationEnd={onVeilEnd} />

      <StatusDock />
      <CommandPalette open={palette} onClose={() => setPalette(false)} />
      {/* a paper, a report, a slide, a card, a case and a 成稿 each open in a sheet over the page that led to them */}
      <AnimatePresence mode="wait">
        {itemId && <ItemDetail key="item" itemId={itemId} initialTab={route.query.get("tab")} passage={route.query.get("q")} onClose={() => navigate(lastAddress)} />}
        {reportId && <ReportDetail key="report" runId={reportId} onClose={() => navigate(lastAddress)} />}
        {slideId && <SlideDetail key="slide" slideId={slideId} onClose={() => navigate(lastAddress)} />}
        {cardId && <CardDetail key="card" cardId={cardId} onClose={() => navigate(lastAddress)} />}
        {caseId && <CaseDetail key="case" caseId={caseId} onClose={() => navigate(lastAddress)} />}
        {docId && <DocDetail key="doc" docId={docId} at={route.query.get("s")} onClose={() => navigate(lastAddress)} />}
      </AnimatePresence>
      <Toasts />
      <Cursor />
    </div>
  );
}
