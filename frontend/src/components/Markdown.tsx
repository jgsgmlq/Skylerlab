import { useCallback, useLayoutEffect, useMemo, useRef, useState, type MouseEvent, type ReactElement, type ReactNode } from "react";
import { AnimatePresence } from "motion/react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { Mermaid } from "./Mermaid";
import { Figure, Lightbox } from "./Lightbox";
import type { SourceRef } from "../types";

const CITE = /^\[?(\d{1,3})\]?$/;
/** The mark of a link to the original, written after a citation number. */
const OUTWARD = "↗";
/** What counts as the content of a line: a letter or a digit, in any script. Marks such as 。 and … do not count. */
const LETTER = /[\p{L}\p{N}]/u;
const CJK = /[\u2e80-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]/;
/** A link whose text is the address itself, as in a reference list. */
const URL_TEXT = /^[a-z][a-z0-9+.-]*:\/\/\S+$/i;
const NUMBER_UNIT = /(\d)[ \u00a0]+([分条篇个次倍年月日号名人张节轮层项位处步所页字秒周天小时])/g;
/**
 * A citation outside code: `[7]`, `[3-5]` or `[1,4]`. A bracket in an escaped title (`\[7\]`) and one that opens a
 * link or a reference definition (`[7](…)`, `[7]: …`) are not citations.
 */
const CITATION = /(```[\s\S]*?```|`[^`\n]*`)|(?<!\\)\[(\d{1,3}(?:\s*[-–,，、]\s*\d{1,3})*)\](?![(:])/g;

/** A number and its unit stay on one line, so a line never ends on a lone 分 or 条. Code blocks are left as they are. */
function keepUnits(markdown: string): string {
  return markdown
    .split(/(```[\s\S]*?```)/)
    .map((part, index) => (index % 2 ? part : part.replace(NUMBER_UNIT, (_match, number: string, unit: string) => `${number}\u00a0${unit}`)))
    .join("");
}

/** The numbers a citation names, with a range such as `3-5` written out. */
function citedNumbers(group: string): number[] {
  return group.split(/\s*[-–,，、]\s*/).flatMap((part) => {
    const [start, end] = part.split(/\s*[-–]\s*/).map(Number);
    return end === undefined ? [start] : Array.from({ length: end - start + 1 }, (_value, offset) => start + offset);
  });
}

/** The marks that keep a citation on the line of the Chinese character it follows; a line never opens on a lone number. */
const JOIN = "\u2060";
const NO_BREAK_SPACE = "\u00a0";

/**
 * The text with every citation turned into what it refers to. The number opens the entry of the knowledge base,
 * and the arrow after it opens the original in a new tab. A number that matches no source is left as it was written.
 *
 * A citation written after a Chinese character is joined to it: Chinese text may break between any two characters,
 * and without the join the last line of a paragraph now and then holds the number and its full stop alone. The
 * space a model writes before the number, after a Chinese character or an English name, becomes one that does
 * not break.
 */
function linkCitations(markdown: string, sources: SourceRef[]): string {
  const byNumber = new Map(sources.map((source) => [source.n, source]));
  if (!byNumber.size) return markdown;
  const quote = (text: string) => text.replace(/"/g, '\\"').replace(/[\r\n]+/g, " ");
  const link = (source: SourceRef) =>
    `[[${source.n}]](#/item/${source.item_id} "${quote(source.title)}")` + (source.url ? `[↗](<${source.url}>)` : "");
  let out = "";
  let last = 0;
  for (const match of markdown.matchAll(CITATION)) {
    const [whole, code, group] = match;
    const at = match.index;
    if (code) continue;  // a code span is left as it was written
    const links = citedNumbers(group).map((number) => byNumber.get(number)).map((source) => source && link(source));
    if (!links.every(Boolean)) continue;
    out += markdown.slice(last, at);
    if (CJK.test(markdown[at - 1] ?? "")) out += JOIN;
    else if (markdown[at - 1] === " ") out = out.slice(0, -1) + NO_BREAK_SPACE;
    out += links.join("");
    last = at + whole.length;
  }
  return out + markdown.slice(last);
}

const components: Components = {
  a: ({ href, title, children }) => {
    const text = typeof children === "string" ? children : "";
    const external = href?.startsWith("http");
    const cite = CITE.exec(text.trim());
    if (cite) {
      // The number opens the entry inside the app; only an address written by the author opens a new tab.
      return (
        <a className="cite" href={href ?? undefined} target={external ? "_blank" : undefined} rel={external ? "noreferrer" : undefined} title={title ?? href} data-n={cite[1]}>
          [{cite[1]}]
        </a>
      );
    }
    if (text.trim() === OUTWARD && external) {
      return (
        <a className="cite-out" href={href} target="_blank" rel="noreferrer" title="在新标签页打开原文" aria-label="在新标签页打开原文">
          {OUTWARD}
        </a>
      );
    }
    const className = [text.includes("未核实") ? "unverified" : "", URL_TEXT.test(text.trim()) ? "url" : ""].join(" ").trim() || undefined;
    return (
      <a href={href} className={className} target={external ? "_blank" : undefined} rel={external ? "noreferrer" : undefined}>
        {children}
      </a>
    );
  },
  img: ({ src, alt }) => <img src={src} alt={alt ?? ""} loading="lazy" />,
  pre: ({ children }) => {
    const child = (Array.isArray(children) ? children[0] : children) as ReactElement<{ className?: string; children?: ReactNode }> | undefined;
    if (child?.props?.className === "language-mermaid") {
      return <Mermaid code={String(child.props.children ?? "").replace(/\n$/, "")} />;
    }
    return <pre>{children}</pre>;
  },
};

/** A character of a block, with the width it is drawn at and the line it sits on. */
type Glyph = { ch: string; width: number; top: number };

/** The last characters of a block that are not spaces, last first, at most `count` of them. */
function lastGlyphs(block: HTMLElement, count: number): Glyph[] {
  const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) nodes.push(node as Text);
  const found: Glyph[] = [];
  const range = document.createRange();
  for (let index = nodes.length - 1; index >= 0 && found.length < count; index--) {
    const data = nodes[index].data;
    for (let i = data.length - 1; i >= 0 && found.length < count; i--) {
      if (!/\S/.test(data[i])) continue;
      range.setStart(nodes[index], i);
      range.setEnd(nodes[index], i + 1);
      const box = range.getBoundingClientRect();
      found.push({ ch: data[i], width: box.width, top: box.top });
    }
  }
  return found;
}

/** The width of the last character when the last line of a block holds one character and nothing but marks after it; otherwise 0. */
function shortTail(block: HTMLElement): number {
  // A citation of three digits and its arrow are seven glyphs: the window reaches past them to the text before.
  const glyphs = lastGlyphs(block, 16);
  if (glyphs.length < 2) return 0;
  const line = glyphs.filter((glyph) => Math.abs(glyph.top - glyphs[0].top) < 2);
  if (line.length === glyphs.length) return 0;
  const letters = line.filter((glyph) => LETTER.test(glyph.ch));
  if (letters.length > 1) return 0;
  // A line that ends on the tail of an address or an identifier is left alone: narrowing it cuts the address further.
  const anchor = letters[0] ?? glyphs[line.length];
  return anchor && CJK.test(anchor.ch) && glyphs[0].width ? glyphs[0].width : 0;
}

/**
 * Chinese text may break between any two characters, so now and then a paragraph ends on a line that holds one
 * character, punctuation after it not counted (高。, 分。). The block is then narrowed by one character at a time,
 * which brings the character before it down as well.
 *
 * A line of two characters or more is left alone. When three characters do not bring the one before down, the
 * block is restored. This is measured rather than left to `text-wrap: pretty`, which avoids short last lines by
 * breaking addresses in two and does not catch every case.
 */
function settleLastLine(block: HTMLElement) {
  block.style.paddingRight = "";
  for (let attempt = 1; attempt <= 3; attempt++) {
    const width = shortTail(block);
    if (!width) return;
    block.style.paddingRight = `${Math.ceil(width * attempt)}px`;
  }
  // Three characters were not enough: undo, rather than leave a ragged edge.
  if (shortTail(block)) block.style.paddingRight = "";
}

/** Keeps the last line of every paragraph and list item from holding a single character, also when the column is resized. */
function useSettledLines(ref: React.RefObject<HTMLDivElement | null>, text: string) {
  useLayoutEffect(() => {
    const root = ref.current;
    if (!root) return;
    // Only blocks that carry text themselves. A block that ends with a nested list or a table gets its
    // last line from that child, and narrowing both would count twice.
    const blocks = Array.from(root.querySelectorAll<HTMLElement>("p, li")).filter((el) => !el.querySelector("p, li, ul, ol, pre, table, .mermaid") && !el.closest("pre, .mermaid, table"));
    const settle = () => {
      for (const block of blocks) settleLastLine(block);
    };
    settle();
    const observer = new ResizeObserver(settle);
    observer.observe(root);
    // a font that arrives late lays the text out again
    void document.fonts?.ready.then(settle);
    return () => observer.disconnect();
  }, [ref, text]);
}

/** What a picture or a diagram in the text becomes when it is shown large. */
function toFigure(node: HTMLElement): Figure | null {
  if (node.tagName === "IMG") {
    const image = node as HTMLImageElement;
    return image.currentSrc || image.src ? { type: "image", src: image.currentSrc || image.src, caption: image.alt } : null;
  }
  return node.querySelector("svg") ? { type: "diagram", html: node.innerHTML } : null;
}

/**
 * Shows Markdown. With `sources`, the citations of the text lead to what they name: the number to the entry of the
 * knowledge base, the arrow after it to the original.
 */
export function Markdown({ text, sources }: { text: string; sources?: SourceRef[] }) {
  const ref = useRef<HTMLDivElement>(null);
  const source = useMemo(() => keepUnits(sources ? linkCitations(text, sources) : text), [text, sources]);
  useSettledLines(ref, source);
  const [view, setView] = useState<{ figures: Figure[]; index: number } | null>(null);
  const close = useCallback(() => setView(null), []);
  const show = useCallback((next: number) => setView((current) => (current ? { ...current, index: next } : current)), []);

  // One listener for the whole text: a click on a picture or a diagram opens it large.
  const open = (event: MouseEvent<HTMLDivElement>) => {
    const root = ref.current;
    const clicked = (event.target as HTMLElement | null)?.closest<HTMLElement>("img, .mermaid");
    if (!root || !clicked || clicked.closest("a")) return; // a picture that is itself a link goes where it links
    const entries = Array.from(root.querySelectorAll<HTMLElement>("img, .mermaid"))
      .map((node) => ({ node, figure: toFigure(node) }))
      .filter((entry): entry is { node: HTMLElement; figure: Figure } => entry.figure !== null);
    const index = entries.findIndex((entry) => entry.node === clicked);
    if (index !== -1) setView({ figures: entries.map((entry) => entry.figure), index });
  };

  return (
    <div className="md" ref={ref} onClick={open}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {source}
      </ReactMarkdown>
      <AnimatePresence>{view && <Lightbox figures={view.figures} index={view.index} onIndex={show} onClose={close} />}</AnimatePresence>
    </div>
  );
}
