export type SourceType = "paper" | "repo" | "model" | "blog" | "news" | "community" | "web";
export type ItemStatus = "inbox" | "reading" | "read" | "ignored";
export type RunStatus = "queued" | "running" | "completed" | "failed" | "cancelled";
export type ReadDepth = "snippet" | "kb" | "fulltext";

export interface TopicRef {
  id: string;
  name: string;
  name_en: string;
}

export interface Analysis {
  title_zh?: string;
  summary?: string;
  ai_analysis?: string;
  key_points?: string[];
  flags?: string[];
  confidence?: "high" | "medium" | "low";
  source_nature?: string;
  analyzer?: string;
  model?: string;
  created_at?: string;
  kind?: string;
  evidence?: { facts?: string[]; opinions?: string[]; community?: string[] };
  popularity?: { level: number | null; evidence?: string };
  technical?: { level: number | null; rationale?: string };
  relevance?: { level: number | null; reason?: string };
  follow_ups?: string[];
}

export interface Item {
  id: string;
  title: string;
  url: string;
  source_name: string;
  /** A followed company this comes from first-hand; null for everyone else. */
  publisher: string | null;
  publisher_name: string;
  source_type: SourceType;
  kind: string;
  author: string | null;
  lang: string | null;
  published_at: string | null;
  event_at: string | null;
  fetched_at: string | null;
  created_at: string;
  mention_count: number;
  is_demo: boolean;
  status: ItemStatus;
  starred: boolean;
  rating: number | null;
  user_note: string;
  /** When the reader first opened the item; null until then. */
  opened_at: string | null;
  analysis_status: "pending" | "done" | "failed" | "skipped";
  analyzer: string;
  analyzed_at: string | null;
  content_status: "none" | "snippet" | "fulltext" | "failed";
  tech_level: number | null;
  pop_level: number | null;
  relevance_level: number | null;
  attention_score: number;
  /** The judgement made at intake: `build`, `eval`, `background`; null until judged. */
  focus: string | null;
  /** Whether the author writes about work they did themselves. */
  first_hand: boolean;
  snippet: string;
  topics: TopicRef[];
  signals: Record<string, number>;
  analysis: Analysis | null;
  feed?: "focus" | "explore";
  reason?: string;
}

export interface Mention {
  url: string;
  provider: string;
  source_name: string;
  found_at: string;
  query: string;
}

export interface Relation {
  target_id: string;
  kind: string;
  reason: string;
}

/** What the knowledge tree holds from an item. */
export interface KnowledgePoint {
  id: string;
  facet_label: string;
  text: string;
  state_label: string;
  starred: boolean;
  /** Set when a newer first-hand article showed the statement to be 过时. */
  stale?: boolean;
}

export interface KnowledgeCard {
  id: string;
  name: string;
  card_kind_label: string;
  /** The branches above the card, from the root down. */
  path: string[];
  /** hand | paper | repo: where what the card says comes from. */
  source: string | null;
  /** What this item gave the card. */
  points: KnowledgePoint[];
  /** Everything the card says, from every source. */
  point_count: number;
}

export interface KnowledgeCase {
  id: string;
  team: string;
  title: string;
  points: number;
}

export interface ItemKnowledge {
  cards: KnowledgeCard[];
  case: KnowledgeCase | null;
}

export interface ItemDetail extends Item {
  extra?: Record<string, unknown>;
  content: { status: string; method: string; format?: string; char_count: number; error: string; fetched_at: string } | null;
  mentions: Mention[];
  relations: Relation[];
  explainer_id: string | null;
  knowledge?: ItemKnowledge;
}

export interface ItemContent {
  status: string;
  method: string;
  format?: string;
  error: string;
  fetched_at: string;
  text: string;
  total_chars: number;
  offset: number;
  next_offset: number | null;
}

export interface RunEvent {
  seq: number;
  kind: string;
  message: string;
  data: Record<string, unknown>;
  created_at: string;
}

export interface SourceRef {
  n: number;
  item_id: string;
  title: string;
  url: string;
  source_name: string;
  source_type: string;
  published_at: string | null;
  snippet: string;
  read_depth: ReadDepth;
}

export interface Proposal {
  type: string;
  title: string;
  reason: string;
  created?: boolean;
  id?: string;
}

export interface Run {
  id: string;
  type: "radar" | "research" | "slide";
  scope: string;
  question: string;
  status: RunStatus;
  depth: string;
  time_range: string;
  preset_id: string | null;
  question_id: string | null;
  error: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  mode: "demo" | "live" | null;
  items: number | null;
  analyzed: number | null;
  sources: number;
  cited: number | null;
  steps: number | null;
  has_report: boolean;
  report_chars: number;
  /** What the run's model calls used, the per-item analysis included; 0 in demo mode. */
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  digest?: string;
  highlights?: number;
  proposals?: number;
  /** The issue of the same question before this one, and how much of this brief it had already cited. */
  previous?: { run_id: string; finished_at: string } | null;
  /** On a daily brief `new` counts its lines about the tree and `background` the headlines. */
  delta?: { new: number; again: number; background?: number } | null;
  /** What the daily brief counted (ADR 0009); absent on a scan of a tracked question. */
  brief?: DailyBrief["counts"] | null;
  /** The title of the daily brief's article (ADR 0011); absent until the model wrote one. */
  headline?: string | null;
  /** A slide run: the deck and the page it is for (kept since 2026-12-21; absent on other runs). */
  deck_id?: string | null;
  slide_id?: string | null;
  /** Set on the scan the scheduler starts: the local time it was due to begin, and how late it began. */
  trigger?: "scheduled" | null;
  scheduled_for?: string | null;
  late_minutes?: number | null;
}

/** A run that is queued or running, as the status dock lists it. */
export interface ActiveRun {
  id: string;
  type: "radar" | "research" | "slide";
  scope: string;
  question: string;
  status: "queued" | "running";
  depth: string;
  trigger?: "scheduled" | null;
  created_at: string;
  started_at: string | null;
  last_event: { seq: number; kind: string; message: string; created_at: string } | null;
}

/** One line of the daily brief: a conclusion about one thing the tree gained since the issue before. */
export interface BriefLine {
  /** What the line is about, as `card:<id>`, `case:<id>`, `stale:<id>` or `doc:<id>`; a section of the article names the lines it draws from by it. Absent on issues written before the article. */
  id?: string;
  kind: "card_new" | "card_updated" | "case" | "stale" | "doc";
  /** With its sources cited as [n]; a number nobody handed out reads 未核实. */
  text: string;
  cites: number[];
  items: string[];
  card: { id: string; name: string; card_kind: string; path: string[] } | null;
  case: { id: string; team: string; title: string } | null;
  point: { id: string; text: string } | null;
  /** The 成稿 a line of kind doc tells of; null for the other kinds. */
  doc: { id: string; title: string; url: string; edition: string } | null;
}

/** One section of the daily brief's article: what it says, and the lines (by `id`) it draws from. */
export interface BriefSection {
  title: string;
  text: string;
  lines: string[];
}

/** The article of the daily brief, written from the lines and the headlines (ADR 0011); the page shows it first. */
export interface BriefArticle {
  /** The day in one line, as the model wrote it; empty on issues written before there were titles. */
  title: string;
  lead: string;
  sections: BriefSection[];
  /** The day's 背景 in a short paragraph; empty when there were none. */
  closing: string;
}

/** The daily brief: an article, the lines of what the tree gained since the issue before, and the headlines of what came in as 背景. */
export interface DailyBrief {
  since: string;
  /** `doc` counts the 成稿 read in since the issue before; absent on issues written before it existed. */
  counts: { card_new: number; card_updated: number; case: number; stale: number; doc?: number; background: number };
  lines: BriefLine[];
  background: Item[];
  cited?: string[];
  unknown_citations?: number[];
  /** Null when the model could not write it or the issue is of demo mode; absent on issues written before it. */
  article?: BriefArticle | null;
}

export interface RadarResult {
  digest: string;
  /** The daily scan's brief, written from the tree (ADR 0009); absent on a scan of a tracked question. */
  brief?: DailyBrief | null;
  highlights: { item_id: string; why: string }[];
  proposals: Proposal[];
  gaps: string;
  sources: SourceRef[];
  mode: "demo" | "live";
  unknown_citations: number[];
  /** The items the brief cites, in order (kept since 2026-12-21; absent on older briefs). */
  cited?: string[];
  previous?: { run_id: string; finished_at: string } | null;
  delta?: { new: number; again: number } | null;
}

export interface ResearchResult {
  sources: SourceRef[];
  insights: string[];
  proposals: { type: string; title: string; reason: string }[];
  validation: { cited: number; fulltext: number; snippet_only: number; unknown_citations: number[]; unregistered_urls: string[] };
  mode: "demo" | "live";
}

export interface SlideResult {
  slide_id: string;
  deck_id: string;
  sources: SourceRef[];
  validation: { cited: number; unverified_values: string[]; problems: string[] };
  mode: "demo" | "live";
}

export interface RunDetail extends Run {
  /** Null until the run completes. */
  result: RadarResult | ResearchResult | SlideResult | Record<string, never> | null;
  stats: Record<string, unknown>;
  report_md: string;
  events: RunEvent[];
}

export interface Topic {
  id: string;
  name: string;
  name_en: string;
  parent_id: string | null;
  description: string;
  aliases: string[];
  origin: string;
  status: string;
  total: number;
  recent: number;
  children?: Topic[];
}

export interface AgentQuestion {
  id: string;
  question: string;
  rationale: string;
  topic_id: string | null;
  topic_name: string | null;
  origin: string;
  status: "active" | "paused" | "archived" | "proposed";
  last_run_id: string | null;
  last_checked_at: string | null;
  created_at: string;
  last_run: Run | null;
}

export interface Lead {
  id: string;
  title: string;
  reason: string;
  origin: string;
  status: "new" | "accepted" | "dismissed";
  source_run_id: string | null;
  target_type: string;
  target_id: string;
  created_at: string;
}

export interface Preset {
  id: string;
  scope: string;
  label: string;
  question: string;
  origin: string;
}

export interface Feed {
  id: string;
  url: string;
  name: string;
  /** The followed company behind the feed, when there is one. */
  publisher: string | null;
  enabled: boolean;
  origin: string;
  last_status: string;
  last_error: string;
  last_fetched_at: string | null;
}

/** What fetching the followed feeds when the Hub is opened brought in. */
export interface FeedPoll {
  skipped: boolean;
  /** `recent`: fetched a moment ago. `busy`: another fetch is running. `off`: feeds are switched off. */
  reason?: "recent" | "busy" | "off";
  at: string | null;
  added: number;
  updated?: number;
  found?: number;
  feeds?: number;
  timed_out?: string[];
  failed?: Record<string, string>;
}

export interface Provider {
  name: string;
  label: string;
  kind: string;
  configured: boolean;
  requires_key: boolean;
  notes: string;
  health: { calls: number; last_success_at: string | null; last_error: string | null };
}

export interface CheckResult {
  llm: { ok: boolean; latency_ms?: number; reply?: string; model?: string; error?: string } | null;
  search: { name: string; ok: boolean; count?: number; error?: string }[];
}

export interface SystemStatus {
  app: { name: string; version: string; today: string };
  llm: { mode: string; provider: string; model: string | null; base_url: string | null; analysis_model?: string | null };
  demo_mode: boolean;
  search: Provider[];
  groups: Record<string, string[]>;
  auto_scan: boolean;
  /** Local time by which the daily scan has finished, "07:00". */
  daily_scan_by?: string;
  /** Left out by a backend older than this field; nothing is taken to be running then. */
  active_runs?: ActiveRun[];
  counts: {
    items: number;
    items_7d: number;
    pending_analysis: number;
    reports: number;
    /** Left out by a backend older than this field. */
    opened?: number;
  };
}

export interface Preferences {
  focus_topic_ids: string[];
  tracked_entities: string[];
  default_time_range: string | null;
  weights: { technical: number; popularity: number; relevance: number; recency: number };
  half_life_days: number;
  exploration_ratio: number;
  auto_scan: boolean;
  /** Local time by which the daily scan has finished, "07:00". */
  daily_scan_by: string;
  max_items_per_scan: number;
  /** What a repository needs in stars, and a paper in citations, to be analysed and carded. A team's own work
   *  is let in whatever its numbers. */
  repo_min_stars?: number;
  paper_min_citations?: number;
  enabled_providers: string[];
}

export interface PreferencesMeta {
  topics: { id: string; name: string; name_en: string; parent_id: string | null }[];
  providers: Provider[];
  provider_labels: Record<string, string>;
  learned_interest: { topic_id: string; topic: string; score: number }[];
  llm: SystemStatus["llm"];
  demo_mode: boolean;
  /** How long before `daily_scan_by` the daily scan begins. */
  scan_lead_minutes: number;
}

export interface Explainer {
  id: string;
  item_id: string;
  markdown: string;
  basis: string;
  generated_by: string;
  model: string;
  citations: SourceRef[];
  created_at: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: SourceRef[];
  meta: { mode?: string; unknown_citations?: number[] };
  created_at: string;
}

export interface Activity {
  id: string;
  kind: string;
  message: string;
  data: Record<string, unknown>;
  created_at: string;
}

/** One of the five forms a generated page takes. The other four are null. */
export type SlideKind = "figure" | "chart" | "table" | "flow" | "bullets";
export interface SlideChart {
  type: "column" | "bar" | "line" | "pie";
  title: string;
  categories: string[];
  series: { name: string; values: number[] }[];
  unit: string;
  /** Where the numbers come from, with the citation numbers of the page. */
  source: string;
}
export interface SlideTable {
  header: string[];
  rows: string[][];
  source: string;
}
/** A figure taken from a source page. `file` is served by the deck's assets route. */
export interface SlideFigure {
  id: string;
  /** What the page says the figure shows. */
  caption: string;
  /** The caption the source page gave it. */
  page_caption: string;
  file: string;
  cite: number | null;
  url: string;
}
export interface SlideFlow {
  steps: { label: string; note: string }[];
}
export interface SlideSpec {
  kind: SlideKind;
  label: string;
  title: string;
  takeaway: string;
  points: string[];
  chart: SlideChart | null;
  table: SlideTable | null;
  figure: SlideFigure | null;
  flow: SlideFlow | null;
  /** What the presenter says; it goes into the notes of the page. */
  notes: string;
  citations: number[];
  demo?: boolean;
}

export interface Slide {
  id: string;
  deck_id: string;
  position: number;
  question: string;
  instruction: string;
  status: RunStatus;
  error: string;
  /** Null until the page is completed. */
  spec: SlideSpec | null;
  sources: SourceRef[];
  run_id: string | null;
  mode: "demo" | "live" | null;
  /** What to check before showing the page: `unverified_values`. */
  flags: string[];
  created_at: string;
  updated_at: string;
}

export interface DeckTheme {
  text?: string;
  background?: string;
  accent1?: string;
  accent2?: string;
  accent3?: string;
  accent4?: string;
  accent5?: string;
  accent6?: string;
}
export interface DeckFace {
  latin?: string;
  east_asian?: string;
}
export interface DeckFonts {
  title?: DeckFace;
  body?: DeckFace;
}
export interface DeckBrief {
  id: string;
  title: string;
  template_name: string;
  ratio: string | null;
  /** The pages the template came with. */
  pages: number;
  keep_template_slides: boolean;
  /** How many pages the deck has, finished or not. */
  count: number;
  done: number;
  created_at: string;
  updated_at: string;
}
export interface DeckDetail extends DeckBrief {
  theme: DeckTheme;
  fonts: DeckFonts;
  size: { width: number | null; height: number | null };
  layouts: { name: string | null; kind: string | null }[];
  slides: Slide[];
}
/** What one page is drawn with, as the sheet that reads it gets it. */
export interface SlideDeck {
  id: string;
  title: string;
  ratio: string | null;
  theme: DeckTheme;
  fonts: DeckFonts;
  keep_template_slides: boolean;
  pages: number;
  done: number;
}

export interface ListResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface Dashboard {
  generated_at: string;
  range_days: number;
  weights: Preferences["weights"];
  has_focus: boolean;
  /** What arrived since the reader opened the home page the time before; null on the first visit. */
  since: { at: string; new_items: number; briefs: number; reports: number } | null;
  /** Whether the lists of what to read leave out what the reader opened, and how many that leaves. */
  unopened: boolean;
  unopened_total: number;
  focus: Item[];
  sections: { models: Item[]; coding: Item[]; agents: Item[]; papers: Item[]; repos: Item[] };
  hidden_gems: Item[];
  leads: Lead[];
  proposed_questions: AgentQuestion[];
  reports: Run[];
  reading_list: Item[];
  topics: Topic[];
  last_scan: Run | null;
}

// -- the knowledge layer ----------------------------------------------------------------
/** An article, a repository or a paper a card or a case rests on. */
export interface KbItemRef {
  id: string;
  title: string;
  url: string;
  source_name: string;
  publisher_name: string;
  source_type: SourceType;
  published_at: string | null;
}

export type CardKind = "architecture" | "method" | "tool" | "benchmark";
export type KbFocus = "build" | "eval";

/** A node of the knowledge tree: a branch, a category that sums up what hangs under it; a card with facets; or a
 * practice case as a leaf under the kind of agent it is about. */
export interface KbNode {
  id: string;
  parent_id: string | null;
  kind: "branch" | "card" | "case";
  card_kind: CardKind | null;
  card_kind_label: string;
  name: string;
  name_en: string;
  focus: KbFocus;
  /** On a branch: the name that never changes, by which the model files a card. */
  key: string;
  /** On a branch: what belongs under it, one sentence. */
  definition: string;
  /** seed | ai | user; case on a case */
  origin: string;
  starred: boolean;
  /** A card the machine made that the reader has not opened yet: 待整理. */
  fresh: boolean;
  /** On a branch the machine grew that the reader has not expanded yet. */
  new?: boolean;
  /** On a branch: one sentence on what is under it now. On a card: its introduction. */
  lead: string;
  /** On a card: hand | paper | repo, where what it says comes from. */
  source?: "hand" | "paper" | "repo" | null;
  /** On a card: who put it where it hangs, the reader or the machine. */
  placed_by?: "ai" | "user" | null;
  opened_at: string | null;
  created_at: string;
  is_root: boolean;
  /** On a case: the 一手作者 it is recorded under. */
  team?: string;
  // on the tree, never on a node read alone
  points?: number;
  items?: number;
  cases?: number;
  cards?: number;
  has_fresh?: boolean;
  has_new?: boolean;
  sources?: { hand: number; paper: number; repo: number };
  children?: KbNode[];
}

/** What the machine proposes to do to the tree, and does only when the reader clicks 应用. */
export interface KbProposal {
  id: string;
  kind: "split" | "merge" | "rename" | "remove";
  node_id: string;
  /** The branch it is about, and where that branch stands. */
  branch: string;
  path: string[];
  title: string;
  why: string;
  /** On a split: the sub-categories and the cards that go into each. On a merge: `into_id`. On a rename: `name`. */
  payload: { groups?: { name: string; definition: string; cards: string[]; card_ids: string[] }[]; into_id?: string; name?: string };
  status: "open" | "applied" | "dismissed";
  created_at: string;
  decided_at: string | null;
}

/** How the cards under a branch are counted by where they come from. */
export const SOURCE_LABEL = { hand: "一手", paper: "论文", repo: "开源" } as const;
export type CardSource = keyof typeof SOURCE_LABEL;

/** The 过时 mark on a statement: the newer first-hand article that set it, the passage it says so in, and why. */
export interface KbStaleMark {
  item: KbItemRef | null;
  quote: string;
  why: string;
  at: string;
}

/** Where a 成稿 writes a statement (ADR 0010): the text, its section, the sentence, and the reference the
 *  sentence cites, with the page of that reference in the library when it is there. */
export interface KbDocPlace {
  doc: { id: string; title: string; url: string };
  section: { id: string; number: string; title: string };
  quote: string;
  ref: { n: number; title: string; url: string; note: string; item_id: string | null } | null;
}

/** A 成稿 as the knowledge page lists it: the text, and what it left on the tree. */
export interface KbDocSummary {
  id: string;
  title: string;
  url: string;
  edition: string;
  dated_at: string | null;
  imported_at: string;
  chars: number;
  counts: { sections: number; points: number; cards: number; stale: number; cases: number };
}

export interface KbDocs {
  docs: KbDocSummary[];
}

/** A statement read from a section of a 成稿, as the 成稿's page lists it. */
export interface KbDocStatement {
  id: string;
  text: string;
  starred: boolean;
  quote: string;
  facet: string;
  card: { id: string; name: string; card_kind_label: string };
  stale: { why: string; by: KbItemRef | null } | null;
  ref: { n: number; title: string; url: string; item_id: string | null } | null;
}

export interface KbDocSection {
  id: string;
  number: string;
  title: string;
  level: number;
  /** Empty when the section was read; otherwise why it was left out. */
  skipped: string;
  chars: number;
  points: KbDocStatement[];
  cases: { id: string; team: string; title: string }[];
}

export interface KbDocDetail extends KbDocSummary {
  stats: Record<string, unknown>;
  new_cards: number;
  sections: KbDocSection[];
}

/** One statement with its source: the atom of the knowledge layer. */
export interface KbPoint {
  id: string;
  facet: string;
  text: string;
  quote: string;
  state: string;
  state_label: string;
  starred: boolean;
  created_at: string;
  item: KbItemRef | null;
  /** Where a 成稿 writes it; empty for a statement that comes from an article only. */
  docs: KbDocPlace[];
  /** Set when a newer first-hand article showed the statement to be 过时. */
  stale: KbStaleMark | null;
}

export interface KbCase {
  id: string;
  team: string;
  title: string;
  focus: string;
  /** active | rejected */
  status: string;
  starred: boolean;
  /** Why the model said the article is not practice, when it did; the reader can undo it. */
  review?: string;
  reviewed_at?: string | null;
  published_at: string | null;
  created_at: string;
  item: KbItemRef | null;
  /** The 成稿 that records the case, when it is not one article's. */
  doc: { id: string; title: string; url: string; section?: string } | null;
  cards: KbNode[];
}

export interface KbTree {
  roots: KbNode[];
  /** What the machine proposes and the reader has not decided yet. */
  proposals?: KbProposal[];
  counts: {
    branches: number;
    cards: number;
    points: number;
    cases: number;
    fresh: number;
    /** Branches the machine grew that the reader has not expanded yet. */
    new?: number;
    /** Cards out of the tree: `signal` when their sources fell short of the thresholds, `stale` when those they
     *  rest on are older than half a year, `reader` by the reader. */
    retired?: { signal?: number; stale?: number; reader?: number };
    /** Statements a newer first-hand article showed to be 过时. */
    stale?: number;
  };
}

export interface KbFacet<T = string> {
  key: T;
  label: string;
  points: KbPoint[];
}

export interface KbCard extends KbNode {
  path: string[];
  aliases: string[];
  facets: KbFacet[];
  facet_options: { value: string; label: string }[];
  tags: string[];
  /** 相关文章与仓库: what the card rests on. */
  articles: KbItemRef[];
  /** 使用案例: the cases that use this card. */
  used_in: KbCase[];
  children: KbNode[];
  /** Where the card may be moved to. */
  places: { id: string; name: string; path: string }[];
  /** The 成稿 that write on the card. */
  docs: { id: string; title: string; url: string }[];
}

export interface KbCaseDetail extends KbCase {
  fields: KbFacet[];
}

export interface KbCases {
  cases: KbCase[];
  total: number;
  teams: [string, number][];
}
