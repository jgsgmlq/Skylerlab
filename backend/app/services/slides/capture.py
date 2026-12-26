"""Photographs the figures of a source page with a headless browser.

The page is opened in Chrome over the DevTools protocol. A script lists what in it is worth showing
(a figure with its caption, a chart, a table) and each of the best few is captured on its own. Nothing
is installed for this: Chrome's own binary is started, spoken to over a WebSocket and closed again.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

MAX_FIGURES = 3
MAX_HEIGHT = 9000  # CSS pixels of a page that are laid out for the capture; what lies below is not reached
_START_TIMEOUT = 15.0

# Banners and bars are taken out of the page before it is judged. Each one is looked at on its own: a rule
# by class name alone once hid an ancestor of the whole article on a site that named it "...overlay...".
# What is hidden is fixed or sticky, or small and named like a banner; never the article, never anything
# inside it that holds a figure.
_HIDE_JS = r"""
(() => {
  if (window.__hubHidden) return; window.__hubHidden = true;
  const root = document.querySelector('article') || document.querySelector('main') || document.body;
  const BANNERS = ['[class*="cookie"]', '[id*="cookie"]', '[class*="consent"]', '[id*="consent"]', '[class*="gdpr"]',
    '[class*="paywall"]', '[class*="newsletter"]', '[class*="subscribe"]', '[class*="popup"]', '[class*="modal"]',
    '[class*="overlay"]', '[role="dialog"]', '[class*="toast"]', '[id^="google_ads"]', '[class*="advert"]'];
  const hide = (el) => el.style.setProperty('display', 'none', 'important');
  const holdsContent = (el) => el.querySelector('figure, table, img, svg');
  for (const selector of BANNERS) {
    for (const el of document.querySelectorAll(selector)) {
      if (el.contains(root)) continue;
      if (root.contains(el) && holdsContent(el)) continue;
      const style = getComputedStyle(el);
      if (style.position !== 'fixed' && el.getBoundingClientRect().height > window.innerHeight * 0.4) continue;
      hide(el);
    }
  }
  for (const el of document.querySelectorAll('header, nav, [class*="sticky"], [class*="fixed"]')) {
    const position = getComputedStyle(el).position;
    if ((position === 'fixed' || position === 'sticky') && !el.contains(root)) hide(el);
  }
})()
"""

# What is worth showing, best first. Captions count most: a figure that the page itself explains is
# the one a slide can use. The rest is size and place in the document.
_CANDIDATES_JS = r"""
(() => {
  const MIN_W = 220, MIN_H = 120, MAX_H = 1600;
  // Checked up to the article itself, never above it: what the page puts around the article is not its doing.
  const CHROME = 'nav, aside, footer, noscript';
  const NOISE = [
    'cookie', 'consent', 'paywall', 'newsletter', 'sidebar', 'related', 'comment', 'author', 'avatar', 'logo', 'advert',
  ].map((word) => `[class*="${word}"]`).join(',');
  const text = (el) =>
    ((el && (el.innerText || el.textContent)) || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0';
  };
  const loaded = (img) => img.tagName !== 'IMG' || (img.complete && img.naturalWidth >= 200);
  const root = document.querySelector('article') || document.querySelector('main') || document.body;
  const within = (el, selector) => {
    for (let node = el; node && node !== root; node = node.parentElement) if (node.matches(selector)) return true;
    return false;
  };
  const pageWidth = document.documentElement.clientWidth;
  const pageHeight = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight);
  const out = [], taken = [];
  const overlaps = (r) => taken.some((s) => {
    const x = Math.min(s.right, r.right) - Math.max(s.left, r.left);
    const y = Math.min(s.bottom, r.bottom) - Math.max(s.top, r.top);
    return x > 0 && y > 0 && (x * y) > 0.6 * Math.min(s.width * s.height, r.width * r.height);
  });
  const push = (el, kind, caption, score, box) => {
    if (!root.contains(el) || within(el, CHROME) || within(el, NOISE) || !visible(el)) return;
    const r = box || el.getBoundingClientRect();
    if (r.width < MIN_W || r.height < MIN_H || r.height > MAX_H || r.width > pageWidth * 1.02) return;
    if (r.bottom < 0 || r.top > pageHeight) return;
    if (overlaps(r)) return;
    taken.push(r);
    out.push({
      kind, caption: caption.slice(0, 200),
      score: score + Math.min(1.5, (r.width * r.height) / (pageWidth * 900)) + (r.top < pageHeight * 0.6 ? 0.5 : 0),
      x: Math.round(r.left + window.scrollX), y: Math.round(r.top + window.scrollY),
      w: Math.round(r.width), h: Math.round(r.height),
    });
  };
  // The picture alone: the page's own caption is kept as text, and the buttons around a figure stay out.
  const mediaBox = (figure) => {
    let box = null;
    for (const part of figure.children) {
      if (part.tagName === 'FIGCAPTION') continue;
      const r = part.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) continue;
      box = box
        ? {
            left: Math.min(box.left, r.left), top: Math.min(box.top, r.top),
            right: Math.max(box.right, r.right), bottom: Math.max(box.bottom, r.bottom),
          }
        : r;
    }
    if (!box) return null;
    return {
      left: box.left, top: box.top, right: box.right, bottom: box.bottom,
      width: box.right - box.left, height: box.bottom - box.top,
    };
  };
  root.querySelectorAll('figure').forEach((figure) => {
    const inner = figure.querySelector('img, svg, canvas, iframe, video');
    const caption = text(figure.querySelector('figcaption')) || (inner.getAttribute('alt') || '');
    if (inner && loaded(inner)) push(figure, 'figure', caption, 3, mediaBox(figure));
  });
  root.querySelectorAll('img').forEach((img) => {
    if (!loaded(img) || img.closest('figure')) return;
    const caption = img.getAttribute('alt') || img.getAttribute('title') || '';
    push(img, 'image', caption, caption ? 2.5 : 2);
  });
  root.querySelectorAll('table').forEach((table) => {
    const holder = table.closest('figure');
    const caption = text(table.querySelector('caption')) || text(holder && holder.querySelector('figcaption'));
    push(table, 'table', caption, caption ? 2.6 : 2.2);
  });
  root.querySelectorAll('svg').forEach((svg) => {
    if (svg.closest('figure')) return;
    push(svg, 'diagram', text(svg.querySelector('title')) || (svg.getAttribute('aria-label') || ''), 1.6);
  });
  return out.sort((a, b) => b.score - a.score).slice(0, 8);
})()
"""

# Walks down the page and back, so that images waiting for the reader to reach them load.
_WAKE_JS = (
    "new Promise((done) => { let y = 0; const h = document.documentElement.scrollHeight;"
    " const step = () => { y += 600; window.scrollTo(0, y);"
    " if (y < h) setTimeout(step, 50); else { window.scrollTo(0, 0); setTimeout(done, 600); } }; step(); })"
)


class CaptureError(Exception):
    """The page could not be photographed."""


class _Client:
    """One WebSocket to the browser. Replies are matched to requests by id; events are not needed."""

    def __init__(self, socket: Any):
        self._socket = socket
        self._next = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self._reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        try:
            async for raw in self._socket:
                message = json.loads(raw)
                future = self._waiting.pop(message.get("id"), None)
                if future is None or future.done():
                    continue
                if "error" in message:
                    future.set_exception(CaptureError(message["error"].get("message", "浏览器返回错误")))
                else:
                    future.set_result(message.get("result", {}))
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            for future in self._waiting.values():
                if not future.done():
                    future.set_exception(CaptureError(f"与浏览器的连接断开（{exc.__class__.__name__}）"))
        finally:
            for future in self._waiting.values():
                if not future.done():
                    future.set_exception(CaptureError("与浏览器的连接已关闭"))

    async def send(
        self, method: str, params: dict[str, Any] | None = None, *, session: str | None = None, timeout: float = 30.0
    ) -> dict[str, Any]:
        self._next += 1
        frame: dict[str, Any] = {"id": self._next, "method": method, "params": params or {}}
        if session:
            frame["sessionId"] = session
        future = asyncio.get_running_loop().create_future()
        self._waiting[self._next] = future
        await self._socket.send(json.dumps(frame))
        return await asyncio.wait_for(future, timeout)

    async def close(self) -> None:
        self._reader.cancel()
        await self._socket.close()


class FigureCapturer:
    """A browser started once and used for several pages, one after the other."""

    def __init__(self, chrome: Path, *, user_agent: str, width: int = 1280, timeout: float = 20.0):
        self._chrome = chrome
        self._user_agent = user_agent
        self._width = width
        self._timeout = timeout
        self._process: asyncio.subprocess.Process | None = None
        self._client: _Client | None = None
        self._profile: Path | None = None

    async def __aenter__(self) -> FigureCapturer:
        await self.start()
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()

    async def start(self) -> None:
        try:
            from websockets.asyncio.client import connect
        except ImportError:  # the legacy client of older versions
            from websockets import connect  # type: ignore[no-redef]
        self._profile = Path(tempfile.mkdtemp(prefix="hub-chrome-"))
        command = [
            str(self._chrome),
            "--headless=new",
            "--remote-debugging-port=0",
            f"--user-data-dir={self._profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-sync",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-default-apps",
            "--disable-breakpad",
            "--mute-audio",
            "--hide-scrollbars",
            "--force-color-profile=srgb",
            f"--window-size={self._width},900",
            "about:blank",
        ]
        self._process = await asyncio.create_subprocess_exec(
            *command, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
        )
        port_file = self._profile / "DevToolsActivePort"
        deadline = time.monotonic() + _START_TIMEOUT
        while not port_file.is_file():
            if self._process.returncode is not None:
                raise CaptureError(f"浏览器启动后退出（退出码 {self._process.returncode}）")
            if time.monotonic() > deadline:
                raise CaptureError("浏览器没有在规定时间内启动")
            await asyncio.sleep(0.1)
        port, _, path = port_file.read_text().partition("\n")
        self._client = _Client(await connect(f"ws://127.0.0.1:{port.strip()}{path.strip()}", max_size=64 * 1024 * 1024))

    async def close(self) -> None:
        if self._client is not None:
            try:
                await asyncio.wait_for(self._client.send("Browser.close", timeout=5.0), 6.0)
            except Exception:
                pass
            await self._client.close()
            self._client = None
        process, self._process = self._process, None
        if process is not None and process.returncode is None:
            try:
                await asyncio.wait_for(process.wait(), 5.0)
            except TimeoutError:
                process.kill()
                await process.wait()
        if self._profile is not None:
            shutil.rmtree(self._profile, ignore_errors=True)
            self._profile = None

    async def capture(
        self, url: str, out_dir: Path, *, prefix: str = "", max_figures: int = MAX_FIGURES
    ) -> list[dict[str, Any]]:
        """Open ``url`` and save up to ``max_figures`` of its figures as PNG files in ``out_dir``.
        Returns what was saved, best first: the kind of figure, its caption on the page and its size."""
        if self._client is None:
            raise CaptureError("浏览器没有启动")
        out_dir.mkdir(parents=True, exist_ok=True)
        target = (await self._client.send("Target.createTarget", {"url": "about:blank"}, timeout=_START_TIMEOUT))[
            "targetId"
        ]
        session = (await self._client.send("Target.attachToTarget", {"targetId": target, "flatten": True}))["sessionId"]

        def send(method: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
            return self._client.send(method, params, session=session, timeout=timeout or self._timeout)  # type: ignore[union-attr]

        try:
            await send("Page.enable")
            await send("Runtime.enable")
            await send(
                "Emulation.setUserAgentOverride",
                {"userAgent": self._user_agent, "acceptLanguage": "zh-CN,zh;q=0.9,en;q=0.8", "platform": "MacIntel"},
            )
            await send(
                "Emulation.setDeviceMetricsOverride",
                {"width": self._width, "height": 900, "deviceScaleFactor": 2, "mobile": False},
            )
            await send("Page.navigate", {"url": url})
            await self._wait_ready(send)
            await asyncio.sleep(1.2)
            try:
                await send("Runtime.evaluate", {"expression": _WAKE_JS, "awaitPromise": True}, 20.0)
            except (TimeoutError, CaptureError):
                pass  # a page that does not scroll is still captured as far as it shows
            metrics = await send("Page.getLayoutMetrics")
            size = metrics.get("cssContentSize") or metrics.get("contentSize") or {}
            height = max(600, min(math.ceil(size.get("height", 900)), MAX_HEIGHT))
            await send(
                "Emulation.setDeviceMetricsOverride",
                {"width": self._width, "height": height, "deviceScaleFactor": 2, "mobile": False},
            )
            await send("Runtime.evaluate", {"expression": _HIDE_JS})
            await asyncio.sleep(0.8)
            result = await send("Runtime.evaluate", {"expression": _CANDIDATES_JS, "returnByValue": True})
            if "exceptionDetails" in result:
                raise CaptureError("页面上找不到可截取的内容")
            candidates = result.get("result", {}).get("value") or []
            figures: list[dict[str, Any]] = []
            page_width = math.ceil(size.get("width", self._width))
            for index, candidate in enumerate(candidates[:max_figures]):
                clip = _clip(candidate, page_width, height)
                shot = await send(
                    "Page.captureScreenshot", {"format": "png", "clip": clip, "captureBeyondViewport": True}, 20.0
                )
                data = base64.b64decode(shot.get("data", ""))
                if len(data) < 2000:
                    continue
                path = out_dir / f"{prefix}figure-{index + 1}.png"
                path.write_bytes(data)
                image_width, image_height = _trim(path)
                figures.append(
                    {
                        "kind": candidate["kind"],
                        "caption": candidate["caption"],
                        "page_width": candidate["w"],
                        "page_height": candidate["h"],
                        "width": image_width,
                        "height": image_height,
                        "file": path.name,
                        "bytes": path.stat().st_size,
                    }
                )
                if len(figures) >= max_figures:
                    break
            return figures
        finally:
            try:
                await self._client.send("Target.closeTarget", {"targetId": target}, timeout=5.0)  # type: ignore[union-attr]
            except Exception:
                pass

    async def _wait_ready(self, send: Any) -> None:
        deadline = time.monotonic() + self._timeout
        while time.monotonic() < deadline:
            try:
                state = await send(
                    "Runtime.evaluate", {"expression": "document.readyState", "returnByValue": True}, 10.0
                )
            except (TimeoutError, CaptureError):
                state = {}
            if (state.get("result") or {}).get("value") == "complete":
                return
            await asyncio.sleep(0.25)
        # A page still loading after its time is photographed as it is.


def _clip(candidate: dict[str, Any], page_width: int, page_height: int) -> dict[str, float]:
    """The figure with a little air around it, kept inside the page. Below it there is almost none, so the
    first line of a caption that follows is not caught."""
    x = max(0.0, float(candidate["x"]) - 6)
    y = max(0.0, float(candidate["y"]) - 6)
    width = min(float(candidate["w"]) + 12, page_width - x)
    height = min(float(candidate["h"]) + 8, page_height - y)
    return {"x": x, "y": y, "width": max(10, width), "height": max(10, height), "scale": 1}


def _trim(path: Path, tolerance: int = 14) -> tuple[int, int]:
    """Cut a margin of one flat colour off a capture, when all four corners agree on it. Many figures sit
    in a wide field of white; on a slide that field is space the page already provides. Returns the size."""
    try:
        from PIL import Image, ImageChops

        image = Image.open(path)
        if image.mode != "RGB":
            background = Image.new("RGBA", image.size, (255, 255, 255, 255))
            image = Image.alpha_composite(background, image.convert("RGBA"))
        image = image.convert("RGB")
    except Exception:
        return 0, 0
    width, height = image.size
    corners = [
        image.getpixel((0, 0)),
        image.getpixel((width - 1, 0)),
        image.getpixel((0, height - 1)),
        image.getpixel((width - 1, height - 1)),
    ]
    average = tuple(sum(corner[channel] for corner in corners) // 4 for channel in range(3))
    if any(abs(corner[channel] - average[channel]) > 6 for corner in corners for channel in range(3)):
        return width, height  # the margin is not one colour: a frame, a gradient, a pattern
    difference = ImageChops.difference(image, Image.new("RGB", image.size, average)).convert("L")
    box = difference.point(lambda value: 255 if value > tolerance else 0).getbbox()
    if box is None:
        return width, height
    pad = 6
    left, top = max(0, box[0] - pad), max(0, box[1] - pad)
    right, bottom = min(width, box[2] + pad), min(height, box[3] + pad)
    if right - left > width * 0.985 and bottom - top > height * 0.985:
        return width, height
    if right - left < 80 or bottom - top < 50:
        return width, height  # almost nothing left: the margin was the picture
    try:
        image.crop((left, top, right, bottom)).save(path)
    except Exception:
        return width, height
    return right - left, bottom - top


def capture_pages(
    pages: list[tuple[str, str]], out_dir: Path, *, chrome: Path, user_agent: str, timeout: float = 20.0
) -> dict[str, list[dict[str, Any]]]:
    """``{url: figures}`` for each ``(url, prefix)``. A page that cannot be photographed maps to an empty list;
    the caller reports it. Runs its own event loop, so it can be called from a worker thread."""
    return asyncio.run(_capture_pages(pages, out_dir, chrome=chrome, user_agent=user_agent, timeout=timeout))


async def _capture_pages(
    pages: list[tuple[str, str]], out_dir: Path, *, chrome: Path, user_agent: str, timeout: float
) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {url: [] for url, _ in pages}
    capturer = FigureCapturer(chrome, user_agent=user_agent, timeout=timeout)
    try:
        await capturer.start()
    except Exception as exc:
        raise CaptureError(f"无法启动浏览器截图（{exc}）") from exc
    try:
        # One tab per page, all at once: the time goes into waiting for pages, not into drawing them.
        outcomes = await asyncio.gather(
            *(capturer.capture(url, out_dir, prefix=prefix) for url, prefix in pages), return_exceptions=True
        )
        for (url, _), outcome in zip(pages, outcomes, strict=True):
            result[url] = [] if isinstance(outcome, BaseException) else outcome
    finally:
        await capturer.close()
    return result
