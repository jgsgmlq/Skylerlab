"""What a WeChat article page (mp.weixin.qq.com) says about itself.

The date is not in a meta tag but in the page's scripts, which do not sit at a fixed offset,
so several spellings are tried in turn. The account name sits in one element."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from app.base.utils import parse_date, squash_ws

ACCOUNT = re.compile(r'id="js_name"[^>]*>\s*([^<]+?)\s*<')
# A unix timestamp is exact. The text forms are Beijing wall-clock time, without a zone.
_STAMP = re.compile(r"""\bvar\s+(?:ct|create_time|oriCreateTime)\s*=\s*["']?(\d{9,11})""")
_LOCAL = re.compile(r"""\b(?:var\s+)?create_?[Tt]ime\s*[:=]\s*["'](\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2})?)["']""")
_AHEAD = timedelta(hours=8)


def page_date(markup: str) -> datetime | None:
    """When the article was published, as naive UTC like every date in the database."""
    stamp = _STAMP.search(markup)
    if stamp:
        return parse_date(int(stamp.group(1)))
    local = _LOCAL.search(markup)
    if not local:
        return None
    parsed = parse_date(local.group(1))
    return parsed - _AHEAD if parsed else None


def has_date(markup: str) -> bool:
    """Whether a date has been read into ``markup`` yet, for a reader that can stop early."""
    return bool(_STAMP.search(markup) or _LOCAL.search(markup))


def page_account(markup: str) -> str:
    match = ACCOUNT.search(markup)
    return squash_ws(match.group(1)) if match else ""
