"""Assembly (ADR 0014). What the base must call back without knowing a domain, the modules that do the work put
into the base's registries here. The base imports nothing of this file; ``Services.build()`` runs it once a
process, so a server, a command or a test that builds the services gets a base that knows what to call.

A retry that stays inside one domain lives with the module that starts that kind of run and is only named here.
The one that crosses domains, a scan that continues a 课题, is written here: it reads the 课题 and starts the
scan. What a site's pages say is collect's to answer: every host a publisher owns is registered with its key,
and ``mp.weixin.qq.com`` additionally with the official accounts swept there and how its pages are read."""

from __future__ import annotations

from typing import Any

_done = False


def register_all() -> None:
    global _done
    if _done:
        return
    from sqlalchemy.orm import Session

    from app.base.registry import AFTER_PREFERENCES_CHANGE, AGENT_TOOLS, RUN_KINDS, SITES, RunKind, Site
    from app.collect import publishers, radar, ranking, weixin
    from app.models import Run
    from app.pipeline import research as research_run
    from app.pipeline import scan, tools
    from app.services import synthesis
    from app.services.research_topics import load_topic
    from app.services.reviews import retry_review
    from app.services.slides import pipeline as slides

    def retry_scan(services: Any, session: Session, old: Run) -> Run:
        """Start the scan again with the same question, depth and time range. The question follows the 课题 now."""
        if old.scope == "industry":
            raise ValueError("每日扫描由日程自己重跑，这里不手动重试")
        question, question_id = old.question, old.question_id
        if old.topic_id:
            topic = load_topic(session, old.topic_id)
            question, question_id = topic.question, topic.legacy_question_id
        new = radar.create_scan(
            session,
            scope="agent",
            question=question,
            question_id=question_id,
            topic_id=old.topic_id,
            time_range=old.time_range,
            depth=old.depth,
            params={"retry_of": old.id, "trigger": "manual"},
        )
        scan.start_scan(services, new)
        return new

    RUN_KINDS.register("radar", RunKind("radar", retry_scan))
    RUN_KINDS.register("research", RunKind("research", research_run.retry_research))
    RUN_KINDS.register("synthesis", RunKind("synthesis", synthesis.retry_synthesis))
    RUN_KINDS.register("review", RunKind("review", retry_review))
    RUN_KINDS.register("slide", RunKind("slide", slides.retry_slide))
    AGENT_TOOLS.register("default", tools.tools_for)

    def refresh_scores(session: Session, preferences: dict[str, Any]) -> None:
        """The scores follow the weights and the half-life."""
        ranking.refresh_all(session, preferences["weights"], preferences["half_life_days"])

    AFTER_PREFERENCES_CHANGE.register("ranking", refresh_scores)

    for publisher in publishers.PUBLISHERS:
        for host in publisher.hosts:
            SITES.register(host, Site(host, publisher=publisher.key))
    wechat_host = "mp.weixin.qq.com"  # the host base/search/wechat.py reads
    SITES.register(
        wechat_host,
        Site(
            wechat_host,
            account_publisher=publishers.account_publisher,
            swept=lambda: [p for p in publishers.PUBLISHERS if p.swept],
            page_account=weixin.page_account,
            page_date=weixin.page_date,
            page_complete=lambda markup: bool(weixin.ACCOUNT.search(markup)) and weixin.has_date(markup),
            recognizes=lambda markup: 'id="js_content"' in markup,  # the one element an article's body is
        ),
    )
    _done = True


def forget_all() -> None:
    """For a test that wants to see registration happen or not happen."""
    global _done
    from app.base.registry import AFTER_PREFERENCES_CHANGE, AGENT_TOOLS, RUN_KINDS, SITES

    for registry in (AGENT_TOOLS, AFTER_PREFERENCES_CHANGE, RUN_KINDS, SITES):
        registry.clear()
    _done = False
