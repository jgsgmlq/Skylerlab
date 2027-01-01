"""One-time migration of the old model into 课题 (plan 12.2, the row 迁移), run by hand from ``backend``:

    .venv/bin/python -m app.services.migrate_topics                    say what would be done, writing nothing
    .venv/bin/python -m app.services.migrate_topics --apply             do it, after a backup next to the database
    .venv/bin/python -m app.services.migrate_topics --db /tmp/copy.db   the same on a copy of the database

What it does, once: every tracked question (``agent_questions``, status ``active``) becomes a topic and a paused
one an archived topic; every question proposed for tracking (``proposed``) becomes a lead, unless a lead says the
same already, and is archived so it is not proposed twice; and ``runs.topic_id`` is filled: a run with a
``question_id`` gets that question's topic, and a research run or a dig with a ``preset_id`` whose question reads
the same as a topic's gets that topic. Leads that are there already are not touched. A second run changes nothing.

It opens the database itself and never runs inside the server. Without ``--apply`` the database is opened
read-only, so nothing can be written by accident; with it, the new tables are made first, as the server would on
its next start, after a copy of the database was put next to it in ``backups/``."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from sqlalchemy import DateTime, String, Text, create_engine, inspect, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import load_settings
from app.db import Base, Database
from app.models import AgentQuestion, Lead, Run
from app.models_topics import ResearchTopic
from app.services.backups import create_backup
from app.utils import name_key, utcnow

TRACKED = ("active", "paused")
COUNTS = (
    ("research_topics", "research_topics", "research_topics", "1 = 1"),
    ("topics_tracking", "  跟踪中", "research_topics", "status = 'tracking'"),
    ("topics_archived", "  已归档", "research_topics", "status = 'archived'"),
    ("leads", "leads", "leads", "1 = 1"),
    ("questions_active", "agent_questions.active", "agent_questions", "status = 'active'"),
    ("questions_paused", "agent_questions.paused", "agent_questions", "status = 'paused'"),
    ("questions_proposed", "agent_questions.proposed", "agent_questions", "status = 'proposed'"),
    ("questions_archived", "agent_questions.archived", "agent_questions", "status = 'archived'"),
    ("runs_with_topic", "runs.topic_id 已挂", "runs", "topic_id is not null"),
)


@dataclass
class Question:
    """A row of ``agent_questions`` as the migration reads it."""

    id: str
    question: str
    rationale: str
    status: str
    last_checked_at: datetime | None
    created_at: datetime


@dataclass
class RunRow:
    """A row of ``runs`` as the migration reads it: only the columns it looks at, ``topic_id`` when there is one."""

    id: str
    type: str
    question: str
    scope: str = ""
    preset_id: str | None = None
    question_id: str | None = None
    topic_id: str | None = None
    finished_at: datetime | None = None


@dataclass
class Plan:
    """What the migration would do, read from the rows that are there."""

    topics: list[Question] = field(default_factory=list)  # tracked questions → topics
    archived: list[Question] = field(default_factory=list)  # paused questions → archived topics
    leads: list[Question] = field(default_factory=list)  # proposed questions → leads
    close: list[Question] = field(default_factory=list)  # proposed questions to archive, made leads or not
    # the runs to hang on a topic, each with the key of the topic's question
    by_question_id: list[tuple[RunRow, str]] = field(default_factory=list)
    by_text: list[tuple[RunRow, str]] = field(default_factory=list)
    unmatched: list[RunRow] = field(default_factory=list)  # the runs the rule is about and no topic took
    elsewhere: int = 0  # the runs the rule is not about: daily scans, slides…


# -- reading ----------------------------------------------------------------------------
def _table_names(session: Session) -> set[str]:
    return set(inspect(session.get_bind()).get_table_names())


def _rows(session: Session, sql: str, table: str, **types: Any) -> list[dict[str, Any]]:
    """The rows of a query on a database that may not have the table yet (one from before the 课题 tables)."""
    try:
        return [dict(row) for row in session.execute(text(sql).columns(**types)).mappings()]
    except OperationalError:
        if table not in _table_names(session):
            return []
        raise


def _questions(session: Session) -> list[Question]:
    rows = _rows(
        session,
        "select id, question, rationale, status, last_checked_at, created_at from agent_questions"
        " order by created_at, id",
        "agent_questions",
        id=String,
        question=Text,
        rationale=Text,
        status=String,
        last_checked_at=DateTime,
        created_at=DateTime,
    )
    return [Question(**row) for row in rows]


def _runs(session: Session) -> list[RunRow]:
    """Every run, oldest first, with the columns that are there: ``topic_id`` only on a database that has it."""
    if "runs" not in _table_names(session):
        return []
    present = {column["name"] for column in inspect(session.get_bind()).get_columns("runs")}
    types = {
        "id": String,
        "type": String,
        "scope": String,
        "question": Text,
        "preset_id": String,
        "question_id": String,
        "topic_id": String,
        "finished_at": DateTime,
    }
    chosen = [name for name in types if name in present]
    rows = _rows(
        session,
        f"select {', '.join(chosen)} from runs order by created_at, id",
        "runs",
        **{name: types[name] for name in chosen},
    )
    return [RunRow(**row) for row in rows]


def _topic_questions(session: Session) -> tuple[set[str], set[str]]:
    """The keys of the questions of the topics there are, and the ids of the old questions they were made from."""
    rows = _rows(
        session,
        "select question, legacy_question_id from research_topics",
        "research_topics",
        question=Text,
        legacy_question_id=String,
    )
    keys = {name_key(row["question"]) for row in rows}
    migrated = {row["legacy_question_id"] for row in rows if row["legacy_question_id"]}
    return keys, migrated


def _by_text(run: RunRow) -> bool:
    """Whether a run is hung on a topic by the text of its question: a research, or an Agent dig with a preset."""
    return run.type == "research" or (run.type == "radar" and run.scope == "agent" and bool(run.preset_id))


def read_plan(session: Session) -> Plan:
    """What has to be done, from the rows that are there. Reads only, and reads a database that has no 课题 tables
    yet, so it can be asked of a copy from before them."""
    questions = _questions(session)
    keys, migrated = _topic_questions(session)
    tracked = [row for row in questions if row.status in TRACKED]
    plan = Plan(
        topics=[row for row in tracked if row.status == "active" and row.id not in migrated],
        archived=[row for row in tracked if row.status == "paused" and row.id not in migrated],
        close=[row for row in questions if row.status == "proposed"],
    )
    lead_keys = {name_key(row["title"]) for row in _rows(session, "select title from leads", "leads", title=Text)}
    plan.leads = [row for row in plan.close if name_key(row.question) not in lead_keys]
    # a run's text is matched with the topics there are and with the ones still to be made
    keys.update(name_key(row.question) for row in tracked)
    by_id = {row.id: name_key(row.question) for row in tracked}
    for run in _runs(session):
        if run.topic_id:
            continue
        if run.question_id and run.question_id in by_id:
            plan.by_question_id.append((run, by_id[run.question_id]))
        elif _by_text(run) and name_key(run.question) in keys:
            plan.by_text.append((run, name_key(run.question)))
        elif run.question_id or _by_text(run):
            plan.unmatched.append(run)
        else:
            plan.elsewhere += 1
    return plan


# -- counting ----------------------------------------------------------------------------
def counts(session: Session) -> dict[str, int]:
    """The row counts the migration is checked by. A table or column that is not there yet counts as nothing."""
    names = _table_names(session)
    has_topic = "runs" in names and "topic_id" in {c["name"] for c in inspect(session.get_bind()).get_columns("runs")}
    out = {}
    for key, _, table, where in COUNTS:
        if table not in names or (key == "runs_with_topic" and not has_topic):
            out[key] = 0
            continue
        out[key] = int(session.execute(text(f"select count(*) from {table} where {where}")).scalar_one())
    return out


# -- writing ------------------------------------------------------------------------------
def apply(session: Session, plan: Plan) -> dict[str, int]:
    """Do the plan. Each step looks again before it writes, so what is there already is never written twice."""
    done = {
        "topics": 0,
        "archived_topics": 0,
        "leads": 0,
        "closed_questions": 0,
        "runs_by_question_id": 0,
        "runs_by_text": 0,
    }
    have = {
        legacy
        for (legacy,) in session.execute(
            select(ResearchTopic.legacy_question_id).where(ResearchTopic.legacy_question_id.is_not(None))
        ).all()
        if legacy
    }
    fresh: set[str] = set()  # the legacy questions whose 课题 this run made
    for row, status in [(row, "tracking") for row in plan.topics] + [(row, "archived") for row in plan.archived]:
        if row.id in have:
            continue
        session.add(
            ResearchTopic(
                question=row.question,
                why=row.rationale or "",
                status=status,
                origin="migrated",
                legacy_question_id=row.id,
                archived_at=utcnow() if status == "archived" else None,
                last_run_at=row.last_checked_at,
                created_at=row.created_at,
            )
        )
        have.add(row.id)
        fresh.add(row.id)
        done["topics" if status == "tracking" else "archived_topics"] += 1
    session.flush()
    lead_keys = {name_key(title) for (title,) in session.execute(select(Lead.title)).all()}
    for row in plan.leads:
        if name_key(row.question) in lead_keys:
            continue
        session.add(
            Lead(
                title=row.question,
                reason=row.rationale or "",
                origin="question",
                status="new",
                evidence=[{"kind": "legacy_question", "id": row.id}],
                created_at=row.created_at,
            )
        )
        lead_keys.add(name_key(row.question))
        done["leads"] += 1
    for row in plan.close:
        proposed = update(AgentQuestion).where(AgentQuestion.id == row.id, AgentQuestion.status == "proposed")
        done["closed_questions"] += session.execute(proposed.values(status="archived")).rowcount
    # the topic each question key stands for: one that is tracked before one that was archived with the same words
    by_key: dict[str, str] = {}
    rows = session.execute(
        select(ResearchTopic.id, ResearchTopic.question).order_by(ResearchTopic.status != "tracking", ResearchTopic.id)
    ).all()
    for topic_id, question in rows:
        by_key.setdefault(name_key(question), topic_id)
    latest: dict[str, datetime] = {}
    for kind, runs in (("runs_by_question_id", plan.by_question_id), ("runs_by_text", plan.by_text)):
        for run, key in runs:
            if key not in by_key:
                continue
            changed = session.execute(
                update(Run).where(Run.id == run.id, Run.topic_id.is_(None)).values(topic_id=by_key[key])
            ).rowcount
            done[kind] += changed
            if changed and run.finished_at is not None:
                latest[by_key[key]] = max(latest.get(by_key[key], run.finished_at), run.finished_at)
    # when the last dig or report on each topic finished: what the question remembered, or a run hung on it now
    for topic_id, when in latest.items():
        topic = session.get(ResearchTopic, topic_id)
        if topic is not None and (topic.last_run_at is None or topic.last_run_at < when):
            topic.last_run_at = when
    session.flush()
    # 「最近有事」要是真的：迁移自己动过行，不算一件事。新课题取旧问题最后一次有事的时刻，或挂上来的任务完成的那一刻
    born = (
        session.execute(
            select(ResearchTopic.id, AgentQuestion.updated_at, ResearchTopic.last_run_at)
            .join(AgentQuestion, AgentQuestion.id == ResearchTopic.legacy_question_id)
            .where(ResearchTopic.legacy_question_id.in_(fresh))
        ).all()
        if fresh
        else []
    )
    for topic_id, seen, last_run in born:
        moments = [moment for moment in (seen, last_run) if moment is not None]
        if moments:
            session.execute(update(ResearchTopic).where(ResearchTopic.id == topic_id).values(updated_at=max(moments)))
    return done


# -- what it says -------------------------------------------------------------------------
def _titled(rows: list[str]) -> list[str]:
    return [f"  · {row}" for row in rows]


def describe(plan: Plan) -> list[str]:
    out = [f"跟踪中的问题 → 课题：{len(plan.topics)}", *_titled([row.question for row in plan.topics])]
    out += [f"暂停的问题 → 已归档的课题：{len(plan.archived)}", *_titled([row.question for row in plan.archived])]
    already = len(plan.close) - len(plan.leads)
    more = f"；另有 {already} 条已有同样的线索，不另立" if already else ""
    out += [f"待定的跟踪问题 → 线索：{len(plan.leads)}{more}", *_titled([row.question for row in plan.leads])]
    out.append(f"任务挂到课题：按 question_id {len(plan.by_question_id)} 个，按问题文本 {len(plan.by_text)} 个")
    lost = [f"{run.id} {run.type}「{run.question}」" for run in plan.unmatched]
    out += [f"没对上的任务：{len(plan.unmatched)}", *_titled(lost)]
    if plan.elsewhere:
        out.append(f"其余 {plan.elsewhere} 个任务不涉及（每日扫描、幻灯片等）")
    return out


def _width(label: str) -> int:
    """How much room a label takes on the line: a Chinese character is two."""
    return len(label) + sum(ord(char) > 0x2E7F for char in label)


def table_of(before: dict[str, int], after: dict[str, int]) -> list[str]:
    width = max(_width(label) for _, label, _, _ in COUNTS)
    return [
        f"  {label}{' ' * (width - _width(label))}  {before.get(key, 0)} → {after.get(key, 0)}"
        for key, label, _, _ in COUNTS
    ]


def _projected(before: dict[str, int], plan: Plan) -> dict[str, int]:
    after = dict(before)
    after["research_topics"] += len(plan.topics) + len(plan.archived)
    after["topics_tracking"] += len(plan.topics)
    after["topics_archived"] += len(plan.archived)
    after["leads"] += len(plan.leads)
    after["questions_proposed"] -= len(plan.close)
    after["questions_archived"] += len(plan.close)
    after["runs_with_topic"] += len(plan.by_question_id) + len(plan.by_text)
    return after


# -- the command line ------------------------------------------------------------------------
def _readonly(path: Path) -> Session:
    """A session on the database opened read-only: a write in what follows fails instead of happening."""
    uri = f"sqlite:///file:{quote(str(path))}?mode=ro&uri=true"
    return Session(bind=create_engine(uri, connect_args={"check_same_thread": False}))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="migrate_topics", description="把旧模型的跟踪问题、待定问题和任务迁到课题。")
    parser.add_argument("--db", default="", help="另一个数据库文件，例如一份副本")
    parser.add_argument("--apply", action="store_true", help="真的写入；不加时只说会做什么，什么都不改")
    args = parser.parse_args(argv)
    # the file is found the way kbcli finds it: --db, else the configured database
    chosen = {"database_path": Path(args.db), "data_dir": Path(args.db).parent} if args.db else {}
    path = load_settings(**chosen).db_path
    if not path.is_file():
        print(f"数据库不存在：{path}")
        return 2
    print(f"数据库：{path}")
    if not args.apply:
        print("只看不改；加 --apply 才写入，写入前先在 backups/ 里留一份备份。")
        session = _readonly(path.resolve())
        try:
            plan = read_plan(session)
            before = counts(session)
            print()
            print("\n".join(describe(plan)))
            print("\n行数（现在 → 之后）：")
            print("\n".join(table_of(before, _projected(before, plan))))
        finally:
            session.close()
            session.get_bind().dispose()
        return 0
    backup = create_backup(path, path.parent / "backups", stem=f"hub-before-topics-{utcnow():%Y%m%d}")
    print(f"备份：{backup}")
    db = Database(path)
    try:
        Base.metadata.create_all(db.engine)
        with db.session() as session:
            before = counts(session)
            plan = read_plan(session)
            done = apply(session, plan)
            session.commit()
            after = counts(session)
        hung = done["runs_by_question_id"] + done["runs_by_text"]
        print()
        print("\n".join(describe(plan)))
        print()
        print(
            f"建成课题 {done['topics']} 个（另有 {done['archived_topics']} 个已归档），线索 {done['leads']} 条，"
            f"归档待定问题 {done['closed_questions']} 条；任务挂到课题 {hung} 个"
        )
        print("\n行数（之前 → 之后）：")
        print("\n".join(table_of(before, after)))
    finally:
        db.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
