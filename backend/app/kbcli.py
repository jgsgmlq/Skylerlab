"""One-off work on the knowledge layer, run by hand from ``backend``:

    .venv/bin/python -m app.kbcli --judge              have the model judge what matters, the rules the rest
    .venv/bin/python -m app.kbcli --db /tmp/copy.db …  the same on a copy of the database, to try it first
    .venv/bin/python -m app.kbcli --judge --limit 200  the same, at most 200 items by the model this run
    .venv/bin/python -m app.kbcli --extract            take the knowledge out of the first-hand articles analysed
    .venv/bin/python -m app.kbcli --extract --limit 40
    .venv/bin/python -m app.kbcli --extract --focus eval   only the articles judged 测评
    .venv/bin/python -m app.kbcli --judge-cases         have the model say which cases from papers are practice
    .venv/bin/python -m app.kbcli --file               have the model file the cards and the cases into the categories
    .venv/bin/python -m app.kbcli --file --limit 40    the same for at most 40 cards, to see how it goes
    .venv/bin/python -m app.kbcli --leads              have the model write the 导语 of every branch that holds cards
    .venv/bin/python -m app.kbcli --signal             read the stars and citations of every paper and repository
    .venv/bin/python -m app.kbcli --signal --refresh   the same, reading again what was refused
    .venv/bin/python -m app.kbcli --tidy               one round of tidying: file, propose, write the 导语
    .venv/bin/python -m app.kbcli --import-doc ../data/docs/harness.md --doc-url <Feishu address>
                                                        read a 成稿 into the knowledge layer (ADR 0010)
    .venv/bin/python -m app.kbcli --import-doc … --sections 8   only one chapter and the sections under it;
                                                        on a 成稿 read before, that chapter alone is replaced
    .venv/bin/python -m app.kbcli --articles           write the article of each daily issue that has none (ADR 0011)
    .venv/bin/python -m app.kbcli --articles --limit 1   the same for the newest issue only, to see how it reads
    .venv/bin/python -m app.kbcli --articles --run <id>  write the article of that one issue again

``--judge`` and ``--extract`` can be given together. The model judges what was analysed (it may feed the cards)
and what still waits for analysis, newest first; the rest of the library is marked by the keywords.
``--limit`` keeps an extraction or a filing to that many articles or cards, so the cost can be measured on a
first slice before the rest. Each article is asked once; an article already extracted is left alone unless
``--force`` is given.

``--signal`` gives every paper and repository in the library its verdict under the thresholds in the
preferences, and takes off the tree, or brings back, what rests on them. Stars are on the repositories already;
a paper is asked from OpenAlex once. What falls short is not analysed and not carded; a threshold changed later
undoes it. ``--tidy`` is what follows every scan, run by hand.

``--articles`` asks for the article of each daily issue that has none, newest first; ``--limit`` keeps it to that
many, and ``--run`` names one issue to write again. An article written before there were headlines gets its
headline alone. The lines and the headlines the issue stored are all it is written from, and what the calls use
is added onto what the scan had used.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, or_, select

from app.base.config import load_settings
from app.base.db import SchemaBehind
from app.base.preferences import get_preferences
from app.base.utils import utcnow
from app.collect import judge
from app.collect.backlog import worth_analysing
from app.container import Services
from app.knowledge import cases, docs, filing, signal, stale, tidy
from app.knowledge.extract import extract_items, needs_extraction
from app.models import Item, ItemContent, KbCase
from app.pipeline import brief
from app.pipeline.seed import seed

CHUNK = judge.JUDGE_BATCH * 10
SIGNAL_CHUNK = 200


def _say(kind: str, message: str, _data: dict | None = None) -> None:
    print(f"{time.strftime('%H:%M:%S')} {kind:>8} {message}", flush=True)


def to_judge(session: Any) -> list[Item]:
    """What the model has not judged yet among the items that matter, newest first."""
    waiting = select(Item.id).where(worth_analysing(signal.allowed()))
    return list(
        session.execute(
            select(Item)
            .where(
                or_(Item.focus == "", func.json_extract(Item.extra, "$.intake.by") == "rule"),
                or_(Item.analysis_status == "done", Item.id.in_(waiting)),
            )
            .order_by(func.coalesce(Item.published_at, Item.created_at).desc(), Item.created_at.desc())
        ).scalars()
    )


def judge_library(services: Any, session: Any, *, limit: int = 0) -> dict[str, Any]:
    """The model judges what was analysed and what waits for analysis; the rules mark everything else."""
    rows = to_judge(session)
    chosen = rows if limit <= 0 else rows[:limit]
    _say("status", f"该由模型判断的 {len(rows)} 条，这一轮判断 {len(chosen)} 条")
    totals: dict[str, int] = {}
    done = 0
    while done < len(chosen):
        outcome = judge.judge_items(services, session, chosen[done : done + CHUNK], emit=_say)
        session.commit()
        for key, value in outcome.focus.items():
            totals[key] = totals.get(key, 0) + value
        if outcome.judged == 0:  # nothing moved: the model is not answering, so do not keep asking
            break
        done += len(chosen[done : done + CHUNK])
    rest = session.execute(select(Item).where(Item.focus == "").order_by(Item.created_at)).scalars()
    rules = judge.judge_by_rules(session, list(rest))
    session.commit()
    return {"model": totals, "rules": rules}


def candidates(session: Any, *, force: bool, focus: str = "") -> list[Item]:
    """The first-hand articles on a 关注点 that were analysed and the tree asks for: never asked, or asked from a
    search snippet with the page read since (``needs_extraction``). With ``force``, all of them."""
    stmt = (
        select(Item)
        .where(Item.analysis_status == "done", Item.focus.in_(judge.FOCUS), Item.first_hand.is_(True))
        .order_by(func.coalesce(Item.published_at, Item.created_at).desc())
    )
    # Only what the model judged first-hand: a judgement by the keywords is too loose to take points from,
    # and what the signal refused is not taken from at all.
    stmt = stmt.where(func.json_extract(Item.extra, "$.intake.by") == "model", signal.allowed())
    if focus in judge.FOCUS:
        stmt = stmt.where(Item.focus == focus)
    rows = list(session.execute(stmt).scalars())
    if not force:
        rows = [item for item in rows if needs_extraction(session, item)]
    # With full text first: an article whose page was read yields more than a search snippet.
    with_text = set(
        session.execute(select(ItemContent.item_id).where(ItemContent.status.in_(("ok", "partial")))).scalars()
    )
    rows.sort(key=lambda item: (item.id not in with_text, -item.attention_score))
    return rows


def paper_cases(session: Any) -> list[KbCase]:
    """The practice cases recorded from papers that nobody has judged yet."""
    return list(
        session.execute(
            select(KbCase)
            .join(Item, Item.id == KbCase.item_id)
            .where(KbCase.status == "active", KbCase.reviewed_at.is_(None), Item.source_type == "paper")
            .order_by(KbCase.created_at)
        ).scalars()
    )


def extract(services: Any, session: Any, *, limit: int, force: bool, focus: str = "") -> dict[str, Any]:
    """Take the knowledge out of the first-hand articles on a 关注点 that were analysed, richest first."""
    rows = candidates(session, force=force, focus=focus)
    chosen = rows if limit <= 0 else rows[:limit]
    _say("status", f"符合条件的 {len(rows)} 篇，这一轮抽 {len(chosen)} 篇")
    outcome = extract_items(services, session, chosen, emit=_say, force=force)
    session.commit()
    return {"articles": outcome.items, "points": outcome.points, "cards": len(outcome.cards), "cases": outcome.cases}


def set_signal(services: Any, session: Any, *, refresh: bool = False) -> dict[str, Any]:
    """Give every paper and repository in the library its verdict, then take off the tree what rests on refused
    ones and bring back what is let in. Stars are on the repositories already; a paper is asked from OpenAlex
    once, or again with ``refresh``."""
    prefs = get_preferences(session)
    rows = list(session.execute(select(Item).where(Item.source_type.in_(signal.SOURCES))).scalars())
    let_in = 0
    for start in range(0, len(rows), SIGNAL_CHUNK):
        chunk = rows[start : start + SIGNAL_CHUNK]
        let_in += len(signal.check(services, session, chunk, prefs, refresh=refresh, emit=_say))
        session.commit()
    refused = len(rows) - let_in
    _say(
        "status",
        f"{len(rows)} 条论文和仓库：放行 {let_in} 条，没到门槛 {refused} 条"
        + f"（star ≥ {prefs['repo_min_stars']}，引用 ≥ {prefs['paper_min_citations']}，大公司团队不限）",
    )
    settled = stale.settle_signal(session)
    session.commit()
    return {"items": len(rows), "let_in": let_in, "refused": refused, **settled}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kbcli", description="Judge the library and fill the knowledge tree.")
    parser.add_argument("--judge", action="store_true", help="have the model judge the items that matter")
    parser.add_argument("--extract", action="store_true", help="take the knowledge out of first-hand articles")
    parser.add_argument(
        "--judge-cases", action="store_true", help="have the model say which cases from papers are practice"
    )
    parser.add_argument(
        "--file", action="store_true", help="have the model file the cards and the cases into the categories"
    )
    parser.add_argument("--leads", action="store_true", help="have the model write the 导语 of each branch")
    parser.add_argument(
        "--signal", action="store_true", help="read the stars and citations of every paper and repository"
    )
    parser.add_argument("--refresh", action="store_true", help="with --signal, read again what was refused before")
    parser.add_argument("--tidy", action="store_true", help="run one round of tidying on the tree")
    parser.add_argument("--limit", type=int, default=0, help="at most this many items, articles or cards")
    parser.add_argument("--force", action="store_true", help="extract again from articles already extracted")
    parser.add_argument("--focus", default="", choices=("", "build", "eval"), help="only articles judged 搭建 or 测评")
    parser.add_argument("--db", default="", help="work on another database file, for example a copy")
    parser.add_argument("--import-doc", default="", help="read a 成稿 into the knowledge layer from a Markdown file")
    parser.add_argument(
        "--doc-url", default="", help="where the reader keeps it; the same address is imported again in place"
    )
    parser.add_argument("--doc-edition", default="", help="what the text says of itself: a revision or a date")
    parser.add_argument("--doc-dated", default="", help="the day this edition stands for, YYYY-MM-DD")
    parser.add_argument("--sections", default="", help="with --import-doc: only this chapter and the sections under it")
    parser.add_argument(
        "--articles", action="store_true", help="write the article of each daily issue that has none, newest first"
    )
    parser.add_argument("--run", default="", help="with --articles: the issue to write again, by its id")
    args = parser.parse_args(argv)
    work = (
        args.judge
        or args.extract
        or args.judge_cases
        or args.file
        or args.leads
        or args.signal
        or args.tidy
        or args.import_doc
        or args.articles
    )
    if not work:
        parser.print_help()
        return 2

    # A copy keeps the try-out from touching the library: both the rows it writes and the model calls it books.
    copy = {"database_path": Path(args.db), "data_dir": Path(args.db).parent} if args.db else {}
    settings = load_settings(**copy)
    services = Services.build(settings)
    started = utcnow()
    try:
        services.db.ensure_schema()
        with services.db.session() as session:
            seed(session)
            session.commit()
            if services.is_demo:
                print("演示模式没有模型，无法判断和抽取；请在 backend/.env 里配置模型")
                return 3
            if args.judge:
                _say(
                    "done",
                    "判断完成："
                    + json.dumps(judge_library(services, session, limit=max(0, args.limit)), ensure_ascii=False),
                )
            if args.judge_cases:
                counts = cases.judge_cases(services, session, paper_cases(session), emit=_say)
                session.commit()
                _say("done", "案例判断完成：" + json.dumps(counts, ensure_ascii=False))
            if args.file:
                taken = filing.file_cards(services, session, emit=_say, limit=max(0, args.limit), force=args.force)
                _say("done", "卡片归位完成：" + json.dumps(taken.summary(), ensure_ascii=False))
                placed = filing.file_cases(services, session, emit=_say)
                _say("done", "案例归位完成：" + json.dumps(placed, ensure_ascii=False))
            if args.leads:
                _say("done", f"导语完成：{filing.write_leads(services, session, emit=_say)} 条")
            if args.signal:
                _say(
                    "done",
                    "信号：" + json.dumps(set_signal(services, session, refresh=args.refresh), ensure_ascii=False),
                )
            if args.tidy:
                _say("done", "整理：" + json.dumps(tidy.tidy(services, session, emit=_say), ensure_ascii=False))
            if args.extract:
                taken = extract(services, session, limit=max(0, args.limit), force=args.force, focus=args.focus)
                _say("done", "抽取完成：" + json.dumps(taken, ensure_ascii=False))
            if args.import_doc:
                dated = datetime.strptime(args.doc_dated, "%Y-%m-%d") if args.doc_dated else None
                doc, total = docs.import_text(
                    services,
                    session,
                    Path(args.import_doc).read_text(encoding="utf-8"),
                    url=args.doc_url,
                    edition=args.doc_edition,
                    dated_at=dated,
                    only=args.sections,
                    emit=_say,
                )
                _say("done", f"读完成稿《{doc.title}》：{docs.describe(total)}")
                for line in docs.report(session, doc):
                    _say("tree", line)
            if args.articles:
                written = brief.rewrite_articles(services, session, emit=_say, limit=max(0, args.limit), only=args.run)
                missed = f"，没写成 {written['unwritten']} 期" if written["unwritten"] else ""
                titled = f"，补标题 {written['titled']} 期" if written["titled"] else ""
                _say("done", f"简报正文：写成 {written['written']} 期" + missed + titled)
    except SchemaBehind as behind:  # this database's tables are behind the code; they move by command only
        print(behind, file=sys.stderr)
        return 3
    finally:
        # The rows of the model calls are written by a thread of their own: let it finish before the count.
        services.close()
    if args.import_doc or args.articles:
        with sqlite3.connect(settings.db_path) as base:
            rows = base.execute(
                "SELECT count(*), coalesce(sum(prompt_tokens), 0), coalesce(sum(completion_tokens), 0) "
                "FROM model_calls WHERE created_at >= ?",
                (started.isoformat(sep=" "),),
            ).fetchone()
        _say("cost", f"{rows[0]} 次请求，输入 {rows[1]}，输出 {rows[2]}，共 {rows[1] + rows[2]} token")
    return 0


if __name__ == "__main__":
    sys.exit(main())
