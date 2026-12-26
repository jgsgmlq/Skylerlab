import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError, api } from "./api";
import type { SystemStatus } from "./types";

export type ToastKind = "info" | "ok" | "error";
export interface Toast {
  id: number;
  kind: ToastKind;
  message: string;
}

interface AppContextValue {
  status: SystemStatus | null;
  statusError: string | null;
  refreshStatus: () => Promise<void>;
  theme: "light" | "dark";
  setTheme: (theme: "light" | "dark") => void;
  toasts: Toast[];
  toast: (message: string, kind?: ToastKind) => void;
  dismissToast: (id: number) => void;
  /** Runs an async call, turning failures into a visible message instead of an unhandled rejection. */
  run: <T>(action: () => Promise<T>, success?: string) => Promise<T | undefined>;
  /** Opens an item in a sheet over the current page. */
  openItem: (id: string) => void;
  /** Items opened since the page loaded, so that a list can mark them without asking again. */
  opened: ReadonlySet<string>;
  noteOpened: (id: string) => void;
  /** Changes each time opening the Hub brought in new items, so that a page which shows them can reload quietly. */
  ingestVersion: number;
}

const AppContext = createContext<AppContextValue | null>(null);

/** How often an opening may fetch the followed feeds. The server keeps its own minimum gap. */
const POLL_EVERY = 10 * 60 * 1000;

function initialTheme(): "light" | "dark" {
  const saved = window.localStorage.getItem("hub-theme");
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [theme, setThemeState] = useState<"light" | "dark">(initialTheme);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [opened, setOpened] = useState<Set<string>>(() => new Set());
  const [ingestVersion, setIngestVersion] = useState(0);
  const nextId = useRef(1);
  const lastPoll = useRef(0);

  const noteOpened = useCallback((id: string) => {
    setOpened((known) => (known.has(id) ? known : new Set(known).add(id)));
  }, []);

  const dismissToast = useCallback((id: number) => setToasts((list) => list.filter((toast) => toast.id !== id)), []);
  const toast = useCallback((message: string, kind: ToastKind = "info") => {
    const id = nextId.current++;
    setToasts((list) => [...list.slice(-3), { id, kind, message }]);
    window.setTimeout(() => dismissToast(id), kind === "error" ? 8000 : 4500);
  }, [dismissToast]);

  const refreshStatus = useCallback(async () => {
    try {
      setStatus(await api.status());
      setStatusError(null);
    } catch (error) {
      setStatusError(error instanceof Error ? error.message : String(error));
    }
  }, []);

  useEffect(() => {
    void refreshStatus();
  }, [refreshStatus]);

  // While a task runs the status dock follows it; otherwise a slow poll is enough to notice one starting.
  const busy = (status?.active_runs?.length ?? 0) > 0;
  useEffect(() => {
    const timer = window.setInterval(() => void refreshStatus(), busy ? 4000 : 15000);
    return () => window.clearInterval(timer);
  }, [refreshStatus, busy]);

  // Opening the Hub, or coming back to it, fetches the followed feeds: no model, no web search, a few seconds.
  const poll = useCallback(async () => {
    const now = Date.now();
    if (now - lastPoll.current < POLL_EVERY) return;
    lastPoll.current = now;
    try {
      if ((await api.pollFeeds()).added > 0) setIngestVersion((version) => version + 1);
    } catch {
      // The page shows what it has; the next opening tries again.
    }
  }, []);

  useEffect(() => {
    void poll();
    const onVisible = () => {
      if (document.visibilityState === "visible") void poll();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [poll]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    window.localStorage.setItem("hub-theme", theme);
  }, [theme]);

  const run = useCallback(
    async <T,>(action: () => Promise<T>, success?: string): Promise<T | undefined> => {
      try {
        const value = await action();
        if (success) toast(success, "ok");
        void refreshStatus(); // an action may have started a task, or analysed items that were waiting
        return value;
      } catch (error) {
        const message = error instanceof ApiError ? error.message : error instanceof Error ? error.message : "操作失败";
        toast(message, "error");
        return undefined;
      }
    },
    [toast, refreshStatus],
  );

  const openItem = useCallback((id: string) => {
    window.location.hash = `/item/${id}`;
  }, []);

  const value = useMemo<AppContextValue>(
    () => ({
      status, statusError, refreshStatus, theme, setTheme: setThemeState, toasts, toast, dismissToast, run, openItem, opened, noteOpened,
      ingestVersion,
    }),
    [status, statusError, refreshStatus, theme, toasts, toast, dismissToast, run, openItem, opened, noteOpened, ingestVersion],
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp(): AppContextValue {
  const context = useContext(AppContext);
  if (!context) throw new Error("useApp must be used inside AppProvider");
  return context;
}
