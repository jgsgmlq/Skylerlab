/** Where a card's 「原文」 leads: the article's sheet, on its text tab, asking for the passage a point was taken from. */
export function sourceAddress(itemId: string, quote?: string | null): string {
  return `/item/${itemId}?tab=source${quote ? `&q=${encodeURIComponent(quote)}` : ""}`;
}

/** Characters read as the same one in the passage and in the text: quote marks, dashes, an ellipsis. */
const FOLDED: Record<string, string> = {
  "“": "'",
  "”": "'",
  "‘": "'",
  "’": "'",
  "–": "-",
  "—": "-",
  "−": "-",
  "…": "...",
  "\u200b": "",
};

/** A run of whitespace stands as one mark, so line breaks on the page do not matter. */
const GAP = "\n";

/** Where one character of the folded text came from. */
type Spot = { node: Text; start: number; end: number };

function even(char: string): string {
  return (FOLDED[char] ?? char).toLowerCase();
}

function foldString(value: string): string {
  let text = "";
  for (const char of value) {
    if (/\s/.test(char)) {
      if (text.at(-1) !== GAP) text += GAP;
    } else {
      text += even(char);
    }
  }
  return text;
}

function textNodes(root: Node): Text[] {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    if (parent && !parent.closest("script, style") && (node as Text).data) nodes.push(node as Text);
  }
  return nodes;
}

function foldNodes(nodes: Text[]): { text: string; spots: Spot[] } {
  let text = "";
  const spots: Spot[] = [];
  const push = (spot: Spot, char: string) => {
    text += char;
    spots.push(spot);
  };
  nodes.forEach((node, index) => {
    // Two runs of text with different parents are two runs on the page too: a passage does not cross them.
    const previous = nodes[index - 1];
    if (previous && previous.parentElement !== node.parentElement && text.at(-1) !== GAP) {
      push({ node, start: 0, end: 0 }, GAP);
    }
    const value = node.data;
    for (let i = 0; i < value.length; i++) {
      const char = value[i];
      // one character of the text may take two units
      const end = i + (char.charCodeAt(0) >= 0xd800 && char.charCodeAt(0) <= 0xdbff ? 2 : 1);
      if (/\s/.test(char)) {
        if (text.at(-1) !== GAP) push({ node, start: i, end }, GAP);
        continue;
      }
      for (const piece of even(char)) push({ node, start: i, end }, piece);
    }
  });
  return { text, spots };
}

/**
 * Finds `passage` in the text drawn under `root` and returns it as a range.
 *
 * The two are compared with case, quote marks and dashes evened out and every run of whitespace as one mark,
 * because a passage as the model copied it differs from the page in line breaks and punctuation. When the whole
 * passage is not there, the answer is the longest part from its start that is, of at least `min` characters.
 * Null when there is no such part.
 */
export function findPassage(root: Node, passage: string, min = 12): Range | null {
  const needle = foldString(passage);
  if (needle.trim().length < min) return null;
  const hay = foldNodes(textNodes(root));
  // Whether a part of this length occurs only grows with the length, so the longest one is found by halving.
  // When one occurs, `high` is its length when the search ends.
  let best = -1;
  let low = min;
  let high = needle.length;
  while (low <= high) {
    const length = Math.floor((low + high) / 2);
    const at = hay.text.indexOf(needle.slice(0, length));
    if (at >= 0) {
      best = at;
      low = length + 1;
    } else {
      high = length - 1;
    }
  }
  if (best < 0) return null;
  const range = document.createRange();
  range.setStart(hay.spots[best].node, hay.spots[best].start);
  const last = hay.spots[best + high - 1];
  range.setEnd(last.node, last.end);
  return range;
}

const NAME = "hub-passage";

/** Marks a passage on the page, where it stays until the sheet closes or another passage is asked for. */
export function markPassage(range: Range): void {
  CSS.highlights?.set(NAME, new Highlight(range));
  (range.startContainer as Text).parentElement?.scrollIntoView({ block: "center" });
}

export function clearPassage(): void {
  CSS.highlights?.delete(NAME);
}
