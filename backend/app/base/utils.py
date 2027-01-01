"""Shared helpers: ids, timestamps, URL normalisation and text utilities."""

from __future__ import annotations

import html
import ipaddress
import re
import secrets
import socket
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ARXIV_PATH = re.compile(r"^/(?:abs|pdf|html|format)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?/?$", re.I)
_HF_PAPER = re.compile(r"^/papers/(\d{4}\.\d{4,5})(?:v\d+)?/?$", re.I)
_DOI_ARXIV = re.compile(r"^/10\.48550/arxiv\.(\d{4}\.\d{4,5})(?:v\d+)?/?$", re.I)
_ALPHAXIV = re.compile(r"^/(?:abs|overview)/(\d{4}\.\d{4,5})(?:v\d+)?/?$", re.I)
_CN_DATE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日(?:[ T]?(\d{1,2}):(\d{2})(?::(\d{2}))?)?")
_HOST_ALIASES = {
    "twitter.com": "x.com",
    "mobile.twitter.com": "x.com",
    "old.reddit.com": "reddit.com",
    "np.reddit.com": "reddit.com",
    "amp.reddit.com": "reddit.com",
}
_YOUTUBE = ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com")
_TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "igshid",
    "mc_cid",
    "mc_eid",
    "spm_id_from",
    "ck_subscriber_id",
    "ref_src",
    "ref_url",
    "sourceid",
    "hsLang",
    "_hsenc",
    "_hsmi",
    "oc",
    "ytclid",
}
_CJK = re.compile(r"[\u4e00-\u9fff]")
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


# -- ids and time ---------------------------------------------------------------
def new_id() -> str:
    """Time-ordered 26-character id (ULID layout), so ids sort by creation time."""
    value = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    out = []
    for _ in range(26):
        value, rem = divmod(value, 32)
        out.append(_CROCKFORD[rem])
    return "".join(reversed(out))


def utcnow() -> datetime:
    """Naive UTC timestamp; every datetime stored in the database uses this convention."""
    return datetime.now(UTC).replace(tzinfo=None)


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")


_DATE_IN_LINK = re.compile(r"/(20\d{2})/(\d{1,2})/(\d{1,2})/")


def date_in_link(url: str) -> datetime | None:
    """The date a blog puts in the address of a post, for feeds and pages that carry it nowhere else."""
    match = _DATE_IN_LINK.search(url)
    if not match:
        return None
    try:
        return datetime(*(int(part) for part in match.groups()), tzinfo=UTC).replace(tzinfo=None)
    except ValueError:
        return None


def parse_date(value: object) -> datetime | None:
    """Parse the date formats seen across feeds and APIs into naive UTC, or ``None``.

    Dates that are implausibly old or in the future are rejected rather than stored.
    """
    if value is None:
        return None
    dt: datetime | None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        stamp = float(value)
        stamp = stamp / 1000 if stamp > 1e11 else stamp
        dt = datetime.fromtimestamp(stamp, tz=UTC)
    else:
        text = str(value).strip()
        if not text:
            return None
        cn = _CN_DATE.match(text)
        if cn:
            year, month, day, hour, minute, second = (int(g) if g else 0 for g in cn.groups())
            dt = datetime(year, month, day, hour, minute, second)
        else:
            dt = None
            try:
                dt = datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))
            except ValueError:
                for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%Y/%m/%d"):
                    try:
                        dt = datetime.strptime(text[:19], fmt)
                        break
                    except ValueError:
                        continue
            if dt is None:
                try:
                    dt = parsedate_to_datetime(text)
                except (TypeError, ValueError, IndexError):
                    return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC).replace(tzinfo=None)
    now = utcnow()
    if dt.year < 1995 or dt > now + timedelta(days=3):
        return None
    return dt


# -- URLs -----------------------------------------------------------------------
def normalize_url(url: str) -> tuple[str, str] | None:
    """Return ``(canonical_url, url_key)`` or ``None`` for values that are not web URLs.

    The key merges the different addresses of one document: arXiv abs/pdf/html links,
    the Hugging Face mirror, the DOI redirect, ``www.`` prefixes and tracking parameters.
    """
    text = (url or "").strip()
    if not text or text.startswith(("mailto:", "javascript:", "data:", "file:")):
        return None
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host:
        return None

    arxiv_id: str | None = None
    if host in ("arxiv.org", "export.arxiv.org"):
        match = _ARXIV_PATH.match(parts.path)
        arxiv_id = match.group(1) if match else None
    elif host == "huggingface.co":
        match = _HF_PAPER.match(parts.path)
        arxiv_id = match.group(1) if match else None
    elif host == "doi.org":
        match = _DOI_ARXIV.match(parts.path)
        arxiv_id = match.group(1) if match else None
    elif host == "alphaxiv.org":
        match = _ALPHAXIV.match(parts.path)
        arxiv_id = match.group(1) if match else None
    if arxiv_id:
        return f"https://arxiv.org/abs/{arxiv_id}", f"arxiv:{arxiv_id.lower()}"

    if host in _YOUTUBE:
        video = dict(parse_qsl(parts.query)).get("v")
        if video:
            return f"https://www.youtube.com/watch?v={video}", f"youtube:{video}"
    if host == "youtu.be" and parts.path.strip("/"):
        video = parts.path.strip("/")
        return f"https://www.youtube.com/watch?v={video}", f"youtube:{video}"

    host = _HOST_ALIASES.get(host, host)
    if host == "x.com" and re.search(r"/status/\d+", parts.path):
        canonical = f"https://x.com{parts.path}"  # everything after the id is a tracking parameter
        return canonical, canonical
    if host.startswith("www.") and host != "www.youtube.com":
        host = host[4:]
    path = unquote(parts.path)

    if host == "github.com":
        segments = [s for s in path.split("/") if s]
        if len(segments) >= 2 and (len(segments) == 2 or (len(segments) == 4 and segments[2] == "tree")):
            owner, repo = segments[0].lower(), segments[1].removesuffix(".git")
            canonical = f"https://github.com/{owner}/{repo}"
            return canonical, canonical

    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = host
    if port and not (parts.scheme == "https" and port == 443) and not (parts.scheme == "http" and port == 80):
        netloc = f"{host}:{port}"
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _is_tracking(k))
    canonical = "https://" + netloc + quote(path, safe="/-._~!$&'()*+,;=:@%")
    if query:
        canonical += "?" + urlencode(query)
    return canonical, canonical


def _is_tracking(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith("utm_") or lowered in _TRACKING_PARAMS


def host_of(url: str | None) -> str:
    try:
        return (urlsplit(url or "").hostname or "").removeprefix("www.").lower()
    except ValueError:
        return ""


# 198.18.0.0/15 is reserved for benchmarking and never routed. A local proxy in TUN mode with fake-IP DNS
# answers every name from this range and makes the real connection itself, so when all of a name's
# addresses lie in it the name is as public as it ever was. Literals are not given that benefit.
_FAKE_IP = ipaddress.ip_network("198.18.0.0/15")


def is_safe_url(url: str, resolver: Callable[[str, None], list] | None = None) -> bool:
    """Reject anything that is not a public http(s) address (blocks localhost and private ranges)."""
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return False
    except ValueError:
        return False
    host = parts.hostname.lower()
    if host in ("localhost", "0.0.0.0") or host.endswith((".local", ".localhost", ".internal")):
        return False
    try:
        literal = ipaddress.ip_address(host)  # literal addresses need no name lookup
    except ValueError:
        try:
            infos = (resolver or socket.getaddrinfo)(host, None)
        except (socket.gaierror, OSError):
            return False
        try:
            addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
        except ValueError:
            return False
        if addresses and all(address in _FAKE_IP for address in addresses):
            return True
    else:
        addresses = [literal]
    return all(
        not (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
            or address.is_multicast
            or address.is_unspecified
        )
        for address in addresses
    )


# -- text -----------------------------------------------------------------------
def squash_ws(text: str | None) -> str:
    return _WS.sub(" ", text or "").strip()


def clamp(value: object, lo: float, hi: float, default: float | None = None) -> float:
    """Coerce model- or user-supplied numbers into ``[lo, hi]``; unusable values fall back."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default if default is not None else lo
    return max(lo, min(hi, number))


def truncate(text: str | None, limit: int, marker: str = "…") -> str:
    text = text or ""
    return text if len(text) <= limit else text[: max(0, limit - 1)].rstrip() + marker


def title_key(title: str | None) -> str:
    lowered = (title or "").lower()
    return re.sub(r"[^\w]+", "", lowered, flags=re.UNICODE)


def name_key(name: str | None) -> str:
    """A name without spaces and punctuation, in lower case: what two names are compared by."""
    return re.sub(r"[\W_]+", "", squash_ws(name or ""), flags=re.UNICODE).lower()[:160]


def strip_html(markup: str | None) -> str:
    text = _TAG.sub(" ", markup or "")
    return squash_ws(html.unescape(text))


def detect_lang(text: str | None) -> str | None:
    if not text:
        return None
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 12:
        return None
    cjk = sum(1 for c in letters if _CJK.match(c))
    return "zh" if cjk / len(letters) > 0.2 else "en"


def _tokens(text: str) -> set[str]:
    lowered = text.lower()
    words = set(re.findall(r"[a-z0-9][a-z0-9+#._-]+", lowered))
    runs = re.findall(r"[\u4e00-\u9fff]+", lowered)
    bigrams = {run[i : i + 2] for run in runs for i in range(len(run) - 1)}
    return words | bigrams


def similarity(left: str, right: str) -> float:
    """Jaccard similarity over word tokens plus CJK bigrams, in ``[0, 1]``."""
    a, b = _tokens(left), _tokens(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def split_sentences(text: str | None, limit: int = 3) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[。！？!?\.])\s+", squash_ws(text)) if p.strip()]
    return parts[:limit]
