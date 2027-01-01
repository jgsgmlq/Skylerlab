"""What may enter the knowledge layer from a source nobody vouches for: a paper or a repository.

The reader wants what the technical teams of large companies publish, and nothing older than half a year. A
repository with a handful of stars and a paper that nobody has cited yet say little, so they stay in the library
and are not taken into the tree until their number rises. A paper or repository of one of the teams in
``TEAM_MARKS`` and ``GITHUB_TEAMS`` is let in whatever its numbers, and so is a paper a conference or journal in
``_VENUE`` took. Stars are read when a repository is collected. For a paper the citations and the authors'
affiliations are read from OpenAlex once, and again when a paper it refused comes up. What was read is kept on
the item, in ``extra.signal``; the verdict is made again from it whenever the thresholds change. Whether a source
is too old is read off the item each time (``fresh``). See ADR 0003.
"""

from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session, attributes

from app.base.utils import iso, squash_ws, utcnow
from app.models import Item

logger = logging.getLogger(__name__)

SOURCES = ("paper", "repo")
OPENALEX = "https://api.openalex.org/works/doi:10.48550/arXiv.{arxiv_id}"
USER_AGENT = "AIIntelligenceHub/0.1 (personal research; knowledge layer signal)"
# The teams whose papers and repositories are wanted whatever their numbers: the first-hand publishers of the
# registry and the research arms of the same companies, plus the AI institutes and laboratories that stand close
# to them. Matched against the affiliation strings a paper lists.
TEAM_MARKS: tuple[tuple[str, str], ...] = (
    ("OpenAI", r"\bopen\s?ai\b"),
    ("Anthropic", r"\banthropic\b"),
    ("Google", r"\bgoogle\b|\bdeepmind\b|\balphabet\b"),
    ("Meta", r"\bmeta\b|\bfacebook\b|\bfair\b|fundamental artificial intelligence research"),
    ("Microsoft", r"\bmicrosoft\b"),
    ("Amazon", r"\bamazon\b|\baws\b|\balexa ai\b"),
    ("Apple", r"\bapple\b"),
    ("NVIDIA", r"\bnvidia\b"),
    ("IBM", r"\bibm\b"),
    ("Adobe", r"\badobe\b"),
    ("Salesforce", r"\bsalesforce\b"),
    ("Intel", r"\bintel\b"),
    ("Qualcomm", r"\bqualcomm\b"),
    ("AMD", r"\bamd\b|advanced micro devices"),
    ("Broadcom", r"\bbroadcom\b|\bvmware\b"),
    ("Databricks", r"\bdatabricks\b|\bmosaic\b"),
    ("Oracle", r"\boracle\b"),
    ("Samsung", r"\bsamsung\b"),
    ("Hugging Face", r"\bhugging\s?face\b"),
    ("Mistral", r"\bmistral\b"),
    ("Cohere", r"\bcohere\b"),
    ("xAI", r"\bx\.?ai\b"),
    ("AI2", r"\bai2\b|allen institute"),
    ("AI21", r"\bai21\b"),
    ("Cursor", r"\bcursor\b|\banysphere\b"),
    ("LangChain", r"\blangchain\b"),
    ("Windsurf", r"\bwindsurf\b|\bcodeium\b"),
    ("Sourcegraph", r"\bsourcegraph\b"),
    ("GitHub", r"\bgithub\b"),
    ("Alibaba", r"\balibaba\b|\baliyun\b|\bqwen\b|\bdamo academy\b|\bmodelscope\b|\btaobao\b|\btmall\b"),
    ("Tencent", r"\btencent\b|\bwechat\b|\bweixin\b"),
    ("ByteDance", r"\bbytedance\b|\bbyte dance\b|\bdoubao\b|\bvolcengine\b"),
    ("Baidu", r"\bbaidu\b"),
    ("Huawei", r"\bhuawei\b|\bnoah'?s ark\b|\bhiascend\b"),
    ("Meituan", r"\bmeituan\b"),
    ("Kuaishou", r"\bkuaishou\b|\bkwai\b"),
    ("Xiaohongshu", r"\bxiaohongshu\b|\brednote\b"),
    ("智谱", r"\bzhipu\b|\bz\.ai\b|\bglm\b|\bthudm\b|knowledge engineering group"),
    ("Moonshot", r"\bmoonshot\b|\bkimi\b"),
    ("MiniMax", r"\bminimax\b"),
    ("StepFun", r"\bstepfun\b|\bstep fun\b|阶跃"),
    ("DeepSeek", r"\bdeepseek\b"),
    ("京东", r"\bjd\.com\b|\bjingdong\b|\bjd ai\b|\bjd research\b"),
    ("网易", r"\bnetease\b|\bfuxi\b"),
    ("SenseTime", r"\bsensetime\b|商汤"),
    ("上海人工智能实验室", r"shanghai (ai|artificial intelligence) lab"),
    ("鹏城实验室", r"peng ?cheng lab"),
    ("上海创智学院", r"shanghai innovation institute"),
    ("智源", r"beijing academy of artificial intelligence|\bbaai\b"),
)
_MARKS = tuple((team, re.compile(mark, re.IGNORECASE)) for team, mark in TEAM_MARKS)
# The GitHub organisations of the same teams, by the owner in the repository's address
GITHUB_TEAMS: dict[str, str] = {
    "openai": "OpenAI",
    "anthropics": "Anthropic",
    "google": "Google",
    "google-deepmind": "Google",
    "google-gemini": "Google",
    "google-research": "Google",
    "deepmind": "Google",
    "facebookresearch": "Meta",
    "meta-llama": "Meta",
    "meta-pytorch": "Meta",
    "microsoft": "Microsoft",
    "microsoft-research": "Microsoft",
    "nvidia": "NVIDIA",
    "apple": "Apple",
    "aws": "Amazon",
    "amazon-science": "Amazon",
    "awslabs": "Amazon",
    "ibm": "IBM",
    "adobe-research": "Adobe",
    "salesforce": "Salesforce",
    "intel": "Intel",
    "qualcomm": "Qualcomm",
    "amd": "AMD",
    "databricks": "Databricks",
    "huggingface": "Hugging Face",
    "mistralai": "Mistral",
    "cohere-ai": "Cohere",
    "xai-org": "xAI",
    "allenai": "AI2",
    "getcursor": "Cursor",
    "anysphere": "Cursor",
    "langchain-ai": "LangChain",
    "windsurf-ai": "Windsurf",
    "sourcegraph": "Sourcegraph",
    "github": "GitHub",
    "alibaba-nlp": "Alibaba",
    "qwenlm": "Alibaba",
    "modelscope": "Alibaba",
    "tencent": "Tencent",
    "tencent-ailab": "Tencent",
    "bytedance": "ByteDance",
    "bytedance-seed": "ByteDance",
    "baidu": "Baidu",
    "huawei-noah": "Huawei",
    "meituan-automedl": "Meituan",
    "meituan": "Meituan",
    "kuaishou": "Kuaishou",
    "zai-org": "智谱",
    "thudm": "智谱",
    "moonshotai": "Moonshot",
    "minimax-ai": "MiniMax",
    "stepfun-ai": "StepFun",
    "deepseek-ai": "DeepSeek",
    "jd-opensource": "京东",
    "netease": "网易",
    "sensetime": "SenseTime",
    "opengvlab": "上海人工智能实验室",
}
_OWNER = re.compile(r"^https?://(?:www\.)?github\.com/([^/]+)/", re.IGNORECASE)
_ARXIV = re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?", re.IGNORECASE)
HALF_YEAR = timedelta(days=183)  # the tree holds nothing older; the library keeps everything
# The conferences and journals whose papers are wanted whatever their citations so far. Matched with the case
# they are written in: a note carries links, and "www" or "nature" in lower case names no venue.
_VENUE = re.compile(
    r"(?<![A-Za-z])(NeurIPS|NIPS|ICML|ICLR|AAAI|IJCAI|AISTATS|UAI|TMLR|JMLR|COLM|ACL|EMNLP|NAACL|CVPR|ICCV|ECCV"
    r"|KDD|SIGIR|WWW|VLDB|ICDE|ICSE|FSE|ASE|ISSTA|OSDI|SOSP|NSDI|EuroSys|CHI|UIST|IEEE S&P|CCS|USENIX Security"
    r"|NDSS|ICRA|IROS|CoRL|Nature)(?![A-Za-z])"
)
_TAKEN = re.compile(r"accept|to appear|appear|camera|publish|proceedings|in press|oral", re.IGNORECASE)
_NOT_TAKEN = re.compile(r"workshop|submitted|under review|submission|rejected|preprint", re.IGNORECASE)


def applies(item: Item) -> bool:
    """Whether a source needs a number to be let in: papers and repositories. A team's own article does not."""
    return item.source_type in SOURCES


def repo_owner(url: str | None) -> str:
    match = _OWNER.match(url or "")
    return match[1].lower() if match else ""


def arxiv_id(item: Item) -> str:
    extra = item.extra or {}
    known = str(extra.get("arxiv_id") or "").strip()
    if known:
        return known.removeprefix("arXiv:")
    match = _ARXIV.search(item.url or "")
    return match[1] if match else ""


def repo_signal(item: Item) -> dict[str, Any]:
    """What is known about a repository without asking anyone: its stars and whether a wanted team owns it."""
    stars = (item.extra or {}).get("stars")
    owner = repo_owner(item.url)
    team = GITHUB_TEAMS.get(owner, "")
    counted = int(stars) if isinstance(stars, int | float) and not isinstance(stars, bool) else None
    return {"kind": "repo", "stars": counted, "owner": owner, "teams": [team] if team else []}


def teams_in(affiliations: list[str]) -> list[str]:
    """The wanted teams among a paper's affiliation strings, each named once."""
    joined = "\n".join(affiliations)
    return [team for team, mark in _MARKS if mark.search(joined)]


def paper_signal(data: dict[str, Any] | None) -> dict[str, Any]:
    """From OpenAlex's record of a paper: its citations and the wanted teams among its authors' affiliations."""
    if not data:
        return {"kind": "paper", "citations": None, "teams": [], "found": False}
    affiliations: list[str] = []
    for author in data.get("authorships") or []:
        affiliations.extend(author.get("raw_affiliation_strings") or [])
        affiliations.extend((place or {}).get("display_name", "") for place in author.get("institutions") or [])
    return {
        "kind": "paper",
        "citations": data.get("cited_by_count"),
        "teams": teams_in(affiliations),
        "found": True,
        "affiliations": [text[:80] for text in affiliations[:6]],
    }


WORKERS = 2  # OpenAlex answers ten requests a second to one caller; more than this is told to wait


def fetch_paper(http: Any, arxiv: str) -> dict[str, Any] | None:
    """OpenAlex's record of a paper by its arXiv id; None when it is not there or was not answered.

    A caller told to wait, or a server that failed, is asked once more after a pause. What comes back None here
    is either a paper OpenAlex does not know, or one it did not answer for: the caller tells them apart by what
    it has read before."""
    if not arxiv:
        return None
    url = OPENALEX.format(arxiv_id=arxiv)
    params = {"select": "cited_by_count,authorships,publication_year"}
    for attempt in (1, 2):
        try:
            answer = http.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=15.0)
        except Exception as exc:  # a lookup that fails leaves the paper unjudged; it is asked again another time
            logger.warning("OpenAlex did not answer for arXiv.%s: %s", arxiv, exc)
            return None
        if answer.status_code in (429, 500, 502, 503, 504) and attempt == 1:
            time.sleep(2.0)
            continue
        break
    if answer.status_code != 200:
        if answer.status_code != 404:
            logger.warning("OpenAlex answered %s for arXiv.%s", answer.status_code, arxiv)
        return None
    return answer.json()


def verdict(signal: dict[str, Any], prefs: dict[str, Any]) -> tuple[bool, str]:
    """Whether a source may enter the knowledge layer, and why not when it may not. A wanted team is let in
    whatever its number, and so is a paper a top conference or journal took. A number that could not be read
    lets the source in for now."""
    if signal.get("teams"):
        return True, "出自 " + "、".join(signal["teams"])
    if signal.get("venue"):
        return True, f"发在 {signal['venue']}"
    if signal.get("kind") == "repo":
        stars, bar = signal.get("stars"), int(prefs.get("repo_min_stars") or 0)
        if stars is None:
            return True, "star 数未知"
        return (stars >= bar), f"star {stars}" + ("" if stars >= bar else f"，门槛 {bar}")
    citations, bar = signal.get("citations"), int(prefs.get("paper_min_citations") or 0)
    if citations is None:
        return True, "引用数未知"
    return (citations >= bar), f"引用 {citations}" + ("" if citations >= bar else f"，门槛 {bar}")


def allowed() -> ColumnElement[bool]:
    """For a query: the item was not refused. What was never judged, and what the reader starred, is allowed."""
    return or_(Item.starred.is_(True), func.coalesce(func.json_extract(Item.extra, "$.signal.ok"), 1) != 0)


def passes(item: Item) -> bool:
    """From what is recorded on the item. A starred item is the reader's own choice; one never refused passes."""
    if item.starred:
        return True
    signal = (item.extra or {}).get("signal")
    return not isinstance(signal, dict) or signal.get("ok") is not False


def paper_venue(item: Item) -> str:
    """The top conference or journal that took a paper, as arXiv's note or journal reference for it says.
    Empty for a preprint, for a workshop paper, and for one only submitted: a workshop takes almost anything,
    and 「影响因子」 is the venue's name more than the paper's citations so far."""
    extra = item.extra or {}
    note = squash_ws(str(extra.get("comment") or ""))
    journal = squash_ws(str(extra.get("journal_ref") or ""))
    if not note and not journal:
        return ""
    text = f"{note} {journal}".strip()
    if _NOT_TAKEN.search(text):
        return ""
    if not journal and not _TAKEN.search(note):
        return ""
    found = _VENUE.search(text)
    return found.group(1) if found else ""


def fresh(item: Item) -> bool | None:
    """Whether a source is from the last half year: the knowledge tree holds nothing older. A repository counts
    by its last update (``event_at``), for a project that is kept up does not grow old; anything else by when
    it was published. None when neither is known."""
    if item.source_type == "repo":
        moment = item.event_at or item.published_at
    else:
        moment = item.published_at or item.created_at
    if moment is None:
        return None
    return moment >= utcnow() - HALF_YEAR


def supports(item: Item) -> bool:
    """Whether a source may hold up a card or a practice case now: it passed the signal and is not too old."""
    return passes(item) and fresh(item) is not False


def record(item: Item, signal: dict[str, Any], prefs: dict[str, Any]) -> bool:
    """Write the signal and the verdict on the item. Returns whether it passes."""
    if item.source_type == "paper":
        signal = {**signal, "venue": paper_venue(item)}  # read off the item each time, so a rule added later holds
    ok, why = verdict(signal, prefs)
    extra = dict(item.extra or {})
    extra["signal"] = {**signal, "ok": ok, "why": why, "checked_at": iso(utcnow())}
    item.extra = extra
    attributes.flag_modified(item, "extra")
    return ok


def check(
    services: Any,
    session: Session,
    items: list[Item],
    prefs: dict[str, Any],
    *,
    refresh: bool = False,
    emit: Any = None,
) -> list[Item]:
    """Give every paper and repository among the items its signal and verdict; return those that pass.

    A paper is asked from OpenAlex when it has no record yet, or, with ``refresh``, always: one refused for want
    of citations may have gathered some since. A paper OpenAlex does not know is asked again next time. One it
    was asked about again and did not answer for keeps what was read before: a lookup that fails is not a paper
    with no citations, and must not let one back that was refused."""
    todo = [item for item in items if applies(item)]
    papers = [item for item in todo if item.source_type == "paper" and (refresh or not _known(item))]
    if papers and emit:
        emit("status", f"查 {len(papers)} 篇论文的引用和作者单位")
    records: dict[int, dict[str, Any] | None] = {}
    if papers:
        with ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="hub-signal") as pool:
            found = list(pool.map(lambda item: fetch_paper(services.http, arxiv_id(item)), papers))
        records = {item.id: data for item, data in zip(papers, found, strict=True)}
    passed: list[Item] = []
    for item in items:
        if not applies(item):
            passed.append(item)
            continue
        stored: dict[str, Any] = (item.extra or {}).get("signal") or {}
        if item.source_type == "repo":
            fresh: dict[str, Any] | None = repo_signal(item)
        elif item.id in records and (records[item.id] is not None or not _known(item)):
            fresh = paper_signal(records[item.id])
        else:
            fresh = None  # nothing new was read: what is recorded stands
        if record(item, fresh if fresh is not None else stored, prefs):
            passed.append(item)
    session.flush()
    return passed


def _known(item: Item) -> bool:
    """Whether a paper's number has been read. One OpenAlex could not find is not known and is asked again."""
    signal = (item.extra or {}).get("signal")
    return isinstance(signal, dict) and bool(signal.get("found"))


def rejudge(session: Session, prefs: dict[str, Any]) -> int:
    """Make the verdict again, under the thresholds set now, for every source whose number was read. Nothing is
    asked from anyone. Returns how many changed their verdict."""
    changed = 0
    rows = session.execute(
        select(Item).where(Item.source_type.in_(SOURCES), func.json_extract(Item.extra, "$.signal").is_not(None))
    ).scalars()
    for item in rows:
        stored = (item.extra or {}).get("signal") or {}
        was = stored.get("ok")
        if item.source_type == "repo":
            now = record(item, repo_signal(item), prefs)
        elif stored.get("found"):
            now = record(item, stored, prefs)
        else:
            continue
        changed += was is not now
    session.flush()
    return changed


def refused(session: Session, days: int = 30) -> list[Item]:
    """Papers and repositories the signal refused, collected in the last ``days`` days. They are asked again."""
    since = utcnow() - timedelta(days=days)
    rows = session.execute(
        select(Item).where(Item.source_type.in_(SOURCES), Item.starred.is_(False), Item.created_at >= since, ~allowed())
    ).scalars()
    return list(rows)


__all__ = [
    "GITHUB_TEAMS",
    "HALF_YEAR",
    "allowed",
    "applies",
    "arxiv_id",
    "check",
    "fetch_paper",
    "fresh",
    "paper_signal",
    "paper_venue",
    "passes",
    "record",
    "refused",
    "rejudge",
    "repo_owner",
    "repo_signal",
    "supports",
    "teams_in",
    "verdict",
]
