"""What is still worth analysing once a scan has taken its share.

With a model a scan analyses at most ``max_items_per_scan`` items, so the library keeps a long tail that was
collected and never analysed. Only a first-hand article on one of the 关注点 adds anything to the knowledge
layer, and anything older than a month is outside what the reader looks at, so those from the last thirty
days keep waiting for a model call. An article from an official source (``items.publisher``: the big company's
own blog or account) is what the reader looks at first and is given the half year the tree keeps. An item the
model has not judged yet counts when it is a paper, a repository, a model card or from an official source: it
is judged first, and the ones about neither 搭建 nor 测评 drop out. A judgement by the keywords alone does not
count: the model confirms it, within minutes for an official source (``collect/judge.py``,
``unjudged_official``) and otherwise when
the item comes up. A paper or repository the signal refused does not count either (``knowledge/signal.py``): it
stays in the library until its number rises. The rest stays 「未分析」 by choice and can still be analysed one at
a time from its own page.
"""

from datetime import timedelta

from sqlalchemy import ColumnElement, and_, func, not_, or_

from app.base.utils import utcnow
from app.collect.judge import FIRST_HAND_TYPES, FOCUS, HALF_YEAR
from app.models import Item

DAYS = 30


def official() -> ColumnElement[bool]:
    """The item comes from an official source: the registry gave it a ``publisher`` (``app/collect/publishers.py``)."""
    return func.coalesce(Item.publisher, "") != ""


def judged_by_model() -> ColumnElement[bool]:
    """The model said what the item is about. False for a judgement by the keywords and for no judgement at all."""
    return func.coalesce(func.json_extract(Item.extra, "$.intake.by"), "") == "model"


def worth_analysing(gate: ColumnElement[bool]) -> ColumnElement[bool]:
    """Items not analysed yet (waiting, or failed and to be tried again) that are still worth a model call.

    ``gate`` is the signal's condition (ADR 0003): the caller hands it in, because the gate is the knowledge
    domain's and collect does not read that domain. An item without a publication date counts from the day it
    was collected.
    """
    dated = func.coalesce(Item.published_at, Item.created_at)
    month, half = utcnow() - timedelta(days=DAYS), utcnow() - HALF_YEAR
    return and_(
        Item.analysis_status != "done",
        or_(and_(official(), dated >= half), and_(not_(official()), dated >= month)),
        gate,
        or_(
            and_(official(), not_(judged_by_model())),
            and_(Item.focus == "", Item.source_type.in_(FIRST_HAND_TYPES)),
            and_(Item.focus.in_(FOCUS), Item.first_hand.is_(True), judged_by_model()),
        ),
    )
