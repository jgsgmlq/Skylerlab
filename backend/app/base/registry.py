"""What the base has to call back without knowing who does it (ADR 0014). The modules that do the work put it here
at assembly (``app/registration.py``); the base only reads.

    RUN_KINDS                how to start again a run that failed, by run type        base/jobs.py
    AGENT_TOOLS              the tools the agent is given, by the name of a tool set  base/agent.py
    SITES                    what the pages of one host say, by host                  base/fetch.py, base/search/
    AFTER_PREFERENCES_CHANGE what follows once the preference rows changed            base/preferences.py

The base imports none of the modules that register. Assembly runs on every build of the services, so a key may
be registered twice, with the same thing; anything else is a mistake and is refused.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.base.utils import host_of
from app.models import Run


class Registry[T]:
    def __init__(self, name: str):
        self.name = name
        self._items: dict[str, T] = {}

    def register(self, key: str, item: T) -> None:
        if key in self._items and self._items[key] is not item:
            raise ValueError(f"{self.name}里「{key}」登记过了另一样东西")
        self._items[key] = item

    def get(self, key: str) -> T | None:
        return self._items.get(key)

    def require(self, key: str) -> T:
        if key not in self._items:
            raise LookupError(f"{self.name}里没有「{key}」：先运行 app.registration.register_all()")
        return self._items[key]

    def __contains__(self, key: object) -> bool:
        return key in self._items

    def names(self) -> list[str]:
        return list(self._items)

    def items(self) -> Iterator[tuple[str, T]]:
        return iter(self._items.items())

    def clear(self) -> None:
        self._items.clear()


@dataclass(frozen=True)
class RunKind:
    """A kind of run. ``retry`` starts the work of a run that failed again as a new run. A kind with no ``retry``
    is not started again by hand: the scheduler runs the daily scan itself (ADR 0009)."""

    name: str
    retry: Callable[[Any, Session, Run], Run] | None = None


def _no_publisher(account: str | None) -> str:
    return ""


def _none_swept() -> list[Any]:
    return []


def _no_account(markup: str) -> str:
    return ""


def _no_date(markup: str) -> datetime | None:
    return None


def _head_complete(markup: str) -> bool:
    return True


def _not_recognized(markup: str) -> bool:
    return False


@dataclass(frozen=True)
class Site:
    """What the base may ask about the pages of one host. The list of publishers and how to read a WeChat page
    are collect's, so collect registers them here. A host that is only one publisher's own site answers the rest
    with nothing."""

    host: str
    publisher: str = ""  # the 一手作者 behind the host, by key
    account_publisher: Callable[[str | None], str] = _no_publisher  # the publisher behind an account on this site
    swept: Callable[[], list[Any]] = _none_swept  # the publishers a scan searches for on this site
    page_account: Callable[[str], str] = _no_account  # the account that posted a page
    page_date: Callable[[str], datetime | None] = _no_date  # when it was posted, naive UTC
    # whether the head read so far holds the account and the date
    page_complete: Callable[[str], bool] = _head_complete
    # whether a page in this markup is this site's, when no address is at hand
    recognizes: Callable[[str], bool] = _not_recognized


RUN_KINDS: Registry[RunKind] = Registry("任务种类")
AGENT_TOOLS: Registry[Callable[..., Any]] = Registry("agent 的工具")
SITES: Registry[Site] = Registry("站点")
AFTER_PREFERENCES_CHANGE: Registry[Callable[[Session, dict[str, Any]], None]] = Registry("偏好设置变了之后")


def site_of(url: str, markup: str = "") -> Site | None:
    """The site a page is on: by its host and, when no address is at hand, by how its markup reads."""
    site = SITES.get(host_of(url))
    if site is None and markup:
        site = next((one for _key, one in SITES.items() if one.recognizes(markup)), None)
    return site


def host_publisher(url: str) -> str:
    """The publisher whose site the address is on, by host and by its subdomains, from what was registered.
    Collect has its own copy for its own list; the base cannot read that one."""
    host = host_of(url)
    while host:
        site = SITES.get(host)
        if site is not None and site.publisher:
            return site.publisher
        host = host.split(".", 1)[1] if "." in host else ""
    return ""


def preferences_changed(session: Session, preferences: dict[str, Any]) -> None:
    """Tell everyone who registered what the preference rows are now."""
    for _key, hook in AFTER_PREFERENCES_CHANGE.items():
        hook(session, preferences)
