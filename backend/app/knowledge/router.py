"""The knowledge layer over HTTP: the tree, a card, a practice case, and what the reader changes on them."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.base.utils import iso, utcnow
from app.knowledge import nodes, reader, tidy, tree
from app.knowledge.schemas import (
    AuthorsResponse,
    CardDetail,
    CasesResponse,
    PointsResponse,
    ProposalsResponse,
    TreeResponse,
)
from app.models import Item, KbCase, KbDoc, KbProposal
from app.research.router import _guard_capacity
from app.schemas.studio import DocsResponse
from app.serializers import run_brief
from app.services import docs, imports

router = APIRouter(prefix="/kb", tags=["kb"])
routers = [router]


class NodeRequest(BaseModel):
    parent_id: str
    # branch | card
    kind: str
    card_kind: str = ""
    name: str = Field(min_length=1, max_length=80)
    name_en: str = Field(default="", max_length=80)


class NodePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    parent_id: str | None = None
    starred: bool | None = None


class MergeRequest(BaseModel):
    into_id: str


class PointPatch(BaseModel):
    # A facet key or the facet's Chinese name
    facet: str | None = None
    starred: bool | None = None
    # false takes off the 过时 mark; the machine marks, the reader only unmarks
    stale: bool | None = None


class NewCard(BaseModel):
    parent_id: str
    card_kind: str = ""
    name: str = Field(min_length=1, max_length=80)
    name_en: str = Field(default="", max_length=80)


class PointCreate(BaseModel):
    """A sentence the reader sinks onto the tree: onto a card that is there (``card_id``) or a new one
    (``new_card``), with the article it rests on as evidence."""

    text: str = Field(min_length=1, max_length=600)
    card_id: str | None = None
    new_card: NewCard | None = None
    facet: str = ""
    item_id: str | None = None
    quote: str = Field(default="", max_length=600)


class CasePatch(BaseModel):
    # active | rejected
    status: str | None = None
    starred: bool | None = None


def _load_case(session: Session, case_id: str) -> KbCase:
    case = session.get(KbCase, case_id)
    if case is None:
        raise LookupError("实践案例不存在")
    return case


@router.get("/tree", response_model=TreeResponse)
def get_tree(session: Session = Depends(get_session)) -> dict[str, Any]:
    return tree.tree(session)


@router.post("/nodes", status_code=201)
def add_node(body: NodeRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    return tree.node_dict(reader.add_node(session, **body.model_dump()))


@router.get("/nodes/{node_id}", response_model=CardDetail)
def get_node(node_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    return tree.card_detail(session, nodes.load_node(session, node_id))


@router.post("/nodes/{node_id}/open")
def open_node(node_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """The reader opened the card, or expanded the branch, so it is no longer 待整理 or 新增."""
    node = nodes.load_node(session, node_id)
    if node.opened_at is None:
        node.opened_at = utcnow()
        session.flush()
    return {"id": node.id, "opened_at": iso(node.opened_at)}


@router.patch("/nodes/{node_id}")
def patch_node(node_id: str, body: NodePatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    node = nodes.load_node(session, node_id)
    if body.starred is not None:
        node.starred = body.starred
    if body.name is not None:
        reader.rename_node(session, node, body.name)
    if "parent_id" in body.model_fields_set:
        reader.move_node(session, node, body.parent_id)
    session.flush()
    if nodes.is_card(node):
        return tree.card_detail(session, node)
    return {**tree.node_dict(node), "path": nodes.node_path(session, node)}


@router.delete("/nodes/{node_id}", status_code=204)
def delete_node(node_id: str, session: Session = Depends(get_session)) -> None:
    """Takes the node out of the tree. What hung under it moves up, and the machine does not make it again."""
    reader.archive_node(session, nodes.load_node(session, node_id))


@router.post("/nodes/{node_id}/merge", status_code=204)
def merge_node(node_id: str, body: MergeRequest, session: Session = Depends(get_session)) -> None:
    reader.merge_nodes(session, nodes.load_node(session, node_id), nodes.load_node(session, body.into_id))


@router.patch("/points/{point_id}")
def patch_point(point_id: str, body: PointPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    point = reader.load_point(session, point_id)
    if body.stale is True:
        raise ValueError("过时由机器根据新一手文章来标，读者只能去掉标记")
    reader.patch_point(session, point, facet=body.facet, starred=body.starred, stale=body.stale)
    return tree.point_dict(
        point,
        session.get(Item, point.item_id) if point.item_id else None,
        places=tree.point_places(session, [point.id]).get(point.id),
    )


@router.post("/points", status_code=201)
def add_point(body: PointCreate, session: Session = Depends(get_session)) -> dict[str, Any]:
    """沉淀一句到知识树: the reader's sentence goes onto one facet of a card as 「我确认的」 (``origin`` reader), with
    the article it rests on as evidence. A card that is not there yet is made first, where the reader put it."""
    if bool(body.card_id) == bool(body.new_card):
        raise ValueError("选一张已有的卡，或者新建一张")
    if body.new_card is not None:
        node = reader.add_node(session, kind="card", **body.new_card.model_dump())
    else:
        node = nodes.load_node(session, body.card_id or "")
    item = session.get(Item, body.item_id) if body.item_id else None
    point = reader.add_reader_point(session, node=node, text=body.text, facet=body.facet, item=item, quote=body.quote)
    session.flush()
    return {
        "point": tree.point_dict(point, item),
        "card": {"id": node.id, "name": node.name, "path": nodes.node_path(session, node)},
    }


@router.get("/points", response_model=PointsResponse)
def list_points(origin: str = Query(default="reader"), session: Session = Depends(get_session)) -> dict[str, Any]:
    """The sentences the reader sank (``origin`` reader, the only kind this lists), newest first, for 「我的」."""
    if origin != "reader":
        raise ValueError("这里只列读者沉淀的句子")
    paths: dict[str, list[str]] = {}
    rows = []
    for point, node, item in tree.reader_points(session):
        if node is not None and node.id not in paths:
            paths[node.id] = nodes.node_path(session, node)
        rows.append(
            {
                **tree.point_dict(point, item),
                "card": {"id": node.id, "name": node.name, "path": paths[node.id]} if node is not None else None,
            }
        )
    return {"points": rows}


@router.get("/cases", response_model=CasesResponse)
def get_cases(
    session: Session = Depends(get_session), limit: int = Query(12, ge=1, le=100), team: str = ""
) -> dict[str, Any]:
    return tree.cases(session, limit=limit, team=team)


@router.get("/cases/{case_id}")
def get_case(case_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    return tree.case_detail(session, _load_case(session, case_id))


@router.patch("/cases/{case_id}")
def patch_case(case_id: str, body: CasePatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    case = _load_case(session, case_id)
    reader.patch_case(session, case, status=body.status, starred=body.starred)
    return tree.case_detail(session, case)


@router.get("/docs", response_model=DocsResponse)
def get_docs(session: Session = Depends(get_session)) -> dict[str, Any]:
    return docs.listing(session)


@router.get("/docs/{doc_id}")
def get_doc(doc_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    doc = session.get(KbDoc, doc_id)
    if doc is None:
        raise LookupError("成稿不存在")
    return docs.detail(session, doc)


class DocImport(BaseModel):
    markdown: str = Field(min_length=imports.MIN_CHARS, max_length=400_000)
    url: str = Field(default="", max_length=500)  # an address imported before is read again in place
    edition: str = Field(default="", max_length=60)


@router.post("/docs", status_code=202)
def import_doc(
    body: DocImport, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """「导入成稿」: the text is put in the database and read with the model as a run the task panel follows."""
    _guard_capacity(services, session)
    run = imports.enqueue(services, session, markdown=body.markdown, url=body.url, edition=body.edition)
    return {"run": run_brief(run)}


@router.get("/docs/{doc_id}/text")
def get_doc_text(doc_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    doc = session.get(KbDoc, doc_id)
    if doc is None:
        raise LookupError("成稿不存在")
    return docs.text(session, doc)


@router.get("/authors", response_model=AuthorsResponse)
def get_authors(session: Session = Depends(get_session), days: int | None = None) -> dict[str, Any]:
    """The 一手作者 registry; with ``days``, each also says how many of its articles are that recent."""
    return {"authors": tree.authors(session, days)}


@router.get("/proposals", response_model=ProposalsResponse)
def list_proposals(
    session: Session = Depends(get_session), status: str | None = None, limit: int = 50
) -> dict[str, Any]:
    """What the machine proposed, newest first: open ones to decide, or the applied and dismissed ones as history.
    The tree endpoint carries the open ones; this is for the rest."""
    stmt = select(KbProposal)
    if status in ("open", "applied", "dismissed", "auto"):
        stmt = stmt.where(KbProposal.status == status)
    rows = session.execute(stmt.order_by(KbProposal.created_at.desc()).limit(max(1, min(limit, 200)))).scalars()
    return {"proposals": [tree.proposal_dict(row, session) for row in rows]}


# -- what the machine proposes -----------------------------------------------------------
@router.post("/proposals/{proposal_id}/apply")
def apply_proposal(proposal_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Do what the proposal says: split a crowded category, fold, rename or remove a sub-category."""
    proposal = tidy.load_proposal(session, proposal_id)
    tidy.apply_proposal(session, proposal)
    return tree.proposal_dict(proposal, session)


@router.post("/proposals/{proposal_id}/dismiss")
def dismiss_proposal(proposal_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """The reader says no. The branch is left alone for a month before the machine proposes again."""
    proposal = tidy.load_proposal(session, proposal_id)
    tidy.dismiss_proposal(session, proposal)
    return tree.proposal_dict(proposal, session)
