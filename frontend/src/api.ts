import type {
  Activity,
  AgentQuestion,
  CheckResult,
  ChatMessage,
  Dashboard,
  Explainer,
  Feed,
  FeedPoll,
  Item,
  ItemContent,
  ItemDetail,
  KbCard,
  KbCaseDetail,
  KbCases,
  KbDocDetail,
  KbDocs,
  KbNode,
  KbPoint,
  KbProposal,
  KbTree,
  Lead,
  ListResponse,
  Preferences,
  PreferencesMeta,
  Preset,
  Run,
  RunDetail,
  Slide,
  SlideDeck,
  SystemStatus,
  Topic,
  DeckBrief,
  DeckDetail,
} from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** Sends a request and reads the answer, whatever its body is (JSON, form data). */
async function send<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError(0, "无法连接后端服务，请确认服务已启动");
  }
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  let payload: unknown = null;
  try {
    payload = text ? JSON.parse(text) : null;
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const detail =
      payload && typeof payload === "object" && "detail" in payload
        ? ((payload as { detail: unknown }).detail as unknown)
        : null;
    const message = Array.isArray(detail)
      ? detail.map((row) => (row as { msg?: string }).msg || "参数不正确").join("；")
      : typeof detail === "string"
        ? detail
        : `请求失败（HTTP ${response.status}）`;
    throw new ApiError(response.status, message);
  }
  return payload as T;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  return send<T>(path, { headers: { "Content-Type": "application/json", ...(init.headers || {}) }, ...init });
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
});

function qs(params: Record<string, unknown>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "" || value === false) continue;
    const values = Array.isArray(value) ? value : [value];
    for (const entry of values) if (entry !== undefined && entry !== null && entry !== "") search.append(key, String(entry));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

export type ItemQuery = {
  q?: string;
  topic_id?: string[];
  with_descendants?: boolean;
  source_type?: string[];
  kind?: string[];
  /** Publisher keys, or `*` for any followed company. */
  publisher?: string[];
  status?: string[];
  starred?: boolean;
  has_note?: boolean;
  unread?: boolean;
  unopened?: boolean;
  is_demo?: boolean | null;
  pending?: boolean;
  ids?: string[];
  min_tech?: number;
  max_pop?: number;
  days?: number;
  sort?: string;
  page?: number;
  page_size?: number;
}

export const api = {
  // system
  status: () => request<SystemStatus>("/system/status"),
  check: () => request<CheckResult>("/system/check", json("POST")),
  models: () => request<{ models: string[] }>("/system/models"),
  activity: (limit = 50) => request<{ activity: Activity[] }>(`/system/activity${qs({ limit })}`),
  loadDemoData: () =>
    request<{ found: number; analyzed: number; failed: number }>("/system/demo-data", json("POST")),
  clearDemoData: () => request<{ deleted: number }>("/system/demo-data", json("DELETE")),

  // dashboard
  dashboard: (days = 7, unopened = false) => request<Dashboard>(`/dashboard${qs({ days, unopened })}`),

  // radar
  presets: () => request<{ presets: Preset[] }>("/radar/presets"),
  addPreset: (body: { scope: string; label: string; question: string }) =>
    request<Preset>("/radar/presets", json("POST", body)),
  deletePreset: (id: string) => request<void>(`/radar/presets/${id}`, json("DELETE")),
  radarRuns: (scope?: string) => request<{ runs: Run[] }>(`/radar/runs${qs({ scope })}`),

  // runs
  runs: (type?: string) => request<{ runs: Run[] }>(`/runs${qs({ type })}`),
  run: (id: string) => request<RunDetail>(`/runs/${id}`),
  runEvents: (id: string, after = 0) =>
    request<{ id: string; status: string; error: string; events: RunDetail["events"] }>(`/runs/${id}/events${qs({ after })}`),
  cancelRun: (id: string) => request<{ ok: boolean }>(`/runs/${id}/cancel`, json("POST")),
  deleteRun: (id: string) => request<void>(`/runs/${id}`, json("DELETE")),

  // agent research radar
  questions: () => request<{ active: AgentQuestion[]; proposed: AgentQuestion[] }>("/agent-questions"),
  addQuestion: (body: { question: string; rationale?: string; topic_id?: string | null }) =>
    request<AgentQuestion>("/agent-questions", json("POST", body)),
  patchQuestion: (id: string, body: { status?: string; rationale?: string }) =>
    request<AgentQuestion>(`/agent-questions/${id}`, json("PATCH", body)),
  deleteQuestion: (id: string) => request<void>(`/agent-questions/${id}`, json("DELETE")),
  dig: (id: string, body: { time_range?: string | null; depth?: string }) =>
    request<Run>(`/agent-questions/${id}/dig`, json("POST", body)),

  // research
  research: (body: { question: string; depth?: string; hints?: string }) =>
    request<Run>("/research", json("POST", body)),

  // leads
  leads: (status?: string) => request<{ leads: Lead[] }>(`/leads${qs({ status })}`),
  addLead: (body: { title: string; reason?: string }) => request<Lead>("/leads", json("POST", body)),
  patchLead: (id: string, status: string) => request<Lead>(`/leads/${id}`, json("PATCH", { status })),
  deleteLead: (id: string) => request<void>(`/leads/${id}`, json("DELETE")),
  researchLead: (id: string) =>
    request<{ lead: Lead; run: Run }>(`/leads/${id}/research`, json("POST", { depth: "standard" })),
  trackLead: (id: string) => request<{ lead: Lead; question_id: string }>(`/leads/${id}/track`, json("POST")),

  // slides
  decks: () => request<{ decks: DeckBrief[] }>("/slides/decks"),
  deck: (id: string) => request<DeckDetail>(`/slides/decks/${id}`),
  /** The template as it was uploaded; the browser sets the multipart content type itself. */
  uploadDeck: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return send<DeckDetail>("/slides/decks", { method: "POST", body });
  },
  patchDeck: (id: string, body: { title?: string; keep_template_slides?: boolean }) =>
    request<DeckDetail>(`/slides/decks/${id}`, json("PATCH", body)),
  deleteDeck: (id: string) => request<void>(`/slides/decks/${id}`, json("DELETE")),
  addSlide: (deckId: string, body: { question: string; instruction?: string }) =>
    request<{ run: Run; slide: Slide }>(`/slides/decks/${deckId}/slides`, json("POST", body)),
  reviseSlide: (id: string, body: { instruction: string }) =>
    request<{ run: Run; slide: Slide }>(`/slides/${id}/revise`, json("POST", body)),
  patchSlide: (id: string, body: { position: number }) => request<Slide>(`/slides/${id}`, json("PATCH", body)),
  deleteSlide: (id: string) => request<void>(`/slides/${id}`, json("DELETE")),
  slide: (id: string) => request<{ slide: Slide; deck: SlideDeck }>(`/slides/${id}`),
  /** The deck as one PowerPoint file, written when it is asked for. */
  deckDownload: (id: string) => `/api/slides/decks/${id}/download`,
  slideAsset: (deckId: string, file: string) => `/api/slides/decks/${deckId}/assets/${file}`,

  // items
  items: (query: ItemQuery) => request<ListResponse<Item>>(`/items${qs(query)}`),
  item: (id: string) => request<ItemDetail>(`/items/${id}`),
  /** Tells the server that the reader opened the item; it keeps the first opening. */
  openItem: (id: string) => request<{ id: string; opened_at: string }>(`/items/${id}/open`, json("POST")),
  content: (id: string, offset = 0, maxChars = 6000) =>
    request<ItemContent>(`/items/${id}/content${qs({ offset, max_chars: maxChars })}`),
  related: (id: string) => request<{ related: (Item & { reason: string; kind: string; score: number })[] }>(`/items/${id}/related`),
  patchItem: (id: string, body: Partial<{ status: string; starred: boolean; rating: number | null; user_note: string; kind: string; title: string }>) =>
    request<ItemDetail>(`/items/${id}`, json("PATCH", body)),
  analyzeItem: (id: string) => request<ItemDetail>(`/items/${id}/analyze`, json("POST")),
  analyzePending: (limit = 10) =>
    request<{ analyzed: number; failed: number; new_topics: string[] }>(`/items/analyze-pending`, json("POST", { limit })),
  fetchContent: (id: string) => request<ItemDetail>(`/items/${id}/fetch`, json("POST")),
  saveFromUrl: (body: { url: string; analyze?: boolean }) => request<ItemDetail>("/items/from-url", json("POST", body)),
  setTopics: (id: string, body: { add: string[]; remove: string[] }) => request<ItemDetail>(`/items/${id}/topics`, json("POST", body)),
  addRelation: (id: string, target_id: string, reason = "") =>
    request<ItemDetail>(`/items/${id}/relations`, json("POST", { target_id, reason })),
  removeRelation: (id: string, targetId: string) => request<void>(`/items/${id}/relations/${targetId}`, json("DELETE")),

  // topics
  topics: () => request<{ tree: Topic[]; proposed: Topic[]; archived: Topic[]; all: Topic[] }>("/topics"),
  addTopic: (body: { name: string; name_en?: string; parent_id?: string | null; description?: string; aliases?: string[] }) =>
    request<Topic>("/topics", json("POST", body)),
  patchTopic: (id: string, body: Partial<{ name: string; name_en: string; parent_id: string | null; description: string; aliases: string[]; status: string }>) =>
    request<Topic>(`/topics/${id}`, json("PATCH", body)),
  mergeTopic: (id: string, into_id: string) => request<void>(`/topics/${id}/merge`, json("POST", { into_id })),

  // tutor
  explainer: (itemId: string) => request<{ explainer: Explainer | null }>(`/items/${itemId}/explainer`),
  createExplainer: (itemId: string, force = false) =>
    request<{ explainer: Explainer }>(`/items/${itemId}/explainer`, json("POST", { force })),
  messages: (itemId: string) =>
    request<{ session_id: string; messages: ChatMessage[] }>(`/items/${itemId}/tutor/messages`),
  chat: (itemId: string, content: string) =>
    request<{ session_id: string; message: ChatMessage }>(`/items/${itemId}/tutor/messages`, json("POST", { content })),

  // preferences
  preferences: () => request<{ preferences: Preferences; meta: PreferencesMeta }>("/preferences"),
  savePreferences: (patch: Record<string, unknown>) =>
    request<{ preferences: Preferences; meta: PreferencesMeta; settled?: { cards?: number; cases?: number; back?: number } }>(
      "/preferences",
      json("PUT", patch),
    ),
  resetLearning: () =>
    request<{ preferences: Preferences; meta: PreferencesMeta }>("/preferences/reset-learning", json("POST")),
  feeds: () => request<{ feeds: Feed[] }>("/feeds"),
  addFeed: (body: { url: string; name?: string }) =>
    request<Feed & { entries: number }>("/feeds", json("POST", body)),
  patchFeed: (id: string, body: { enabled?: boolean; name?: string }) => request<Feed>(`/feeds/${id}`, json("PATCH", body)),
  deleteFeed: (id: string) => request<void>(`/feeds/${id}`, json("DELETE")),
  checkFeeds: () => request<{ results: { id: string; ok: boolean; entries?: number; error?: string }[] }>("/feeds/check", json("POST")),
  /** Fetches the followed feeds once and keeps what is new. No model, no web search. */
  pollFeeds: () => request<FeedPoll>("/feeds/poll", json("POST")),

  // the knowledge layer
  kbTree: () => request<KbTree>("/kb/tree"),
  kbDocs: () => request<KbDocs>("/kb/docs"),
  kbDoc: (id: string) => request<KbDocDetail>(`/kb/docs/${id}`),
  kbCard: (id: string) => request<KbCard>(`/kb/nodes/${id}`),
  /** Says that the reader opened the card, which ends its 待整理. */
  openCard: (id: string) => request<{ id: string; opened_at: string }>(`/kb/nodes/${id}/open`, json("POST")),
  addNode: (body: { parent_id: string; kind: string; card_kind?: string; name: string; name_en?: string }) =>
    request<KbNode>("/kb/nodes", json("POST", body)),
  patchNode: (id: string, body: { name?: string; parent_id?: string | null; starred?: boolean }) =>
    request<KbCard>(`/kb/nodes/${id}`, json("PATCH", body)),
  deleteNode: (id: string) => request<void>(`/kb/nodes/${id}`, json("DELETE")),
  mergeNode: (id: string, into_id: string) => request<void>(`/kb/nodes/${id}/merge`, json("POST", { into_id })),
  patchPoint: (id: string, body: { facet?: string; starred?: boolean; stale?: boolean }) =>
    request<KbPoint>(`/kb/points/${id}`, json("PATCH", body)),
  kbCases: (limit = 12) => request<KbCases>(`/kb/cases${qs({ limit })}`),
  kbCase: (id: string) => request<KbCaseDetail>(`/kb/cases/${id}`),
  patchCase: (id: string, body: { status?: string; starred?: boolean }) =>
    request<KbCaseDetail>(`/kb/cases/${id}`, json("PATCH", body)),
  /** Does what the proposal says: nothing on the tree moves before this. */
  applyProposal: (id: string) => request<KbProposal>(`/kb/proposals/${id}/apply`, json("POST")),
  /** The reader says no; the branch is left alone for a while before the machine proposes again. */
  dismissProposal: (id: string) => request<KbProposal>(`/kb/proposals/${id}/dismiss`, json("POST")),
};
