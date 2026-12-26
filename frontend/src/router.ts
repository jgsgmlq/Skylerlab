import { useEffect, useRef, useState } from "react";

export interface Route {
  path: string;
  segments: string[];
  query: URLSearchParams;
}

function parse(): Route {
  const raw = window.location.hash.replace(/^#/, "") || "/";
  const [pathPart, queryPart = ""] = raw.split("?");
  const path = pathPart.startsWith("/") ? pathPart : `/${pathPart}`;
  return { path, segments: path.split("/").filter(Boolean), query: new URLSearchParams(queryPart) };
}

/** `#/item/<id>`, `#/report/<id>`, `#/slide/<id>`, `#/card/<id>`, `#/case/<id>` and `#/doc/<id>` are drawn over the page that opened them; the page keeps its own address meanwhile. */
const OVERLAYS = new Set(["item", "report", "slide", "card", "case", "doc"]);

export function isOverlay(route: Route): boolean {
  return OVERLAYS.has(route.segments[0]);
}

/** Minimal hash router: no dependency, works when the backend serves a single HTML file. */
export function navigate(to: string): void {
  window.location.hash = to.startsWith("#") ? to.slice(1) : to;
}

/** Where the page was scrolled when an overlay opened, so closing the overlay puts it back. */
let overlayScroll: number | null = null;

export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(parse);
  const current = useRef(route);

  useEffect(() => {
    const onChange = () => {
      const next = parse();
      const previous = current.current;
      const fromOverlay = isOverlay(previous);
      const toOverlay = isOverlay(next);
      if (!fromOverlay && toOverlay) overlayScroll = window.scrollY;
      else if (fromOverlay && !toOverlay) {
        if (overlayScroll !== null) window.scrollTo({ top: overlayScroll });
        overlayScroll = null;
      }
      // A change of page is not scrolled here: App swaps the page under cover and scrolls it then. Scrolling
      // now would jump the old page to its top while it is still in view.
      current.current = next;
      setRoute(next);
    };
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  return route;
}

/** The route of the page itself: unchanged while an item is drawn over it. */
export function usePageRoute(): Route {
  const route = useRoute();
  const page = useRef(route);
  if (!isOverlay(route)) page.current = route;
  return page.current;
}

export function useSearchParam(key: string): [string | null, (value: string | null) => void] {
  const route = usePageRoute();
  const value = route.query.get(key);
  const set = (next: string | null) => {
    const query = new URLSearchParams(route.query);
    if (next === null || next === "") query.delete(key);
    else query.set(key, next);
    const suffix = query.toString();
    navigate(`${route.path}${suffix ? `?${suffix}` : ""}`);
  };
  return [value, set];
}
