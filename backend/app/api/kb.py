"""The knowledge layer over HTTP: the tree, a card, a practice case, and what the reader changes on them."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api import get_session
from app.models import Item, KbCase, KbDoc
from app.services import docs, kb
from app.utils import iso, utcnow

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


class CasePatch(BaseModel):
    # active | rejected
    status: str | None = None
    starred: bool | None = None


def _load_case(session: Session, case_id: str) -> KbCase:
    case = session.get(KbCase, case_id)
    if case is None:
        raise LookupError("实践案例不存在")
    return case


@router.get("/tree")
def get_tree(session: Session = Depends(get_session)) -> dict[str, Any]:
    return kb.tree(session)


@router.post("/nodes", status_code=201)
def add_node(body: NodeRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    return kb.node_dict(kb.add_node(session, **body.model_dump()))


@router.get("/nodes/{node_id}")
def get_node(node_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    return kb.card_detail(session, kb.load_node(session, node_id))


@router.post("/nodes/{node_id}/open")
def open_node(node_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """The reader opened the card, or expanded the branch, so it is no longer 待整理 or 新增."""
    node = kb.load_node(session, node_id)
    if node.opened_at is None:
        node.opened_at = utcnow()
        session.flush()
    return {"id": node.id, "opened_at": iso(node.opened_at)}


@router.patch("/nodes/{node_id}")
def patch_node(node_id: str, body: NodePatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    node = kb.load_node(session, node_id)
    if body.starred is not None:
        node.starred = body.starred
    if body.name is not None:
        kb.rename_node(session, node, body.name)
    if "parent_id" in body.model_fields_set:
        kb.move_node(session, node, body.parent_id)
    session.flush()
    if kb.is_card(node):
        return kb.card_detail(session, node)
    return {**kb.node_dict(node), "path": kb.node_path(session, node)}


@router.delete("/nodes/{node_id}", status_code=204)
def delete_node(node_id: str, session: Session = Depends(get_session)) -> None:
    """Takes the node out of the tree. What hung under it moves up, and the machine does not make it again."""
    kb.archive_node(session, kb.load_node(session, node_id))


@router.post("/nodes/{node_id}/merge", status_code=204)
def merge_node(node_id: str, body: MergeRequest, session: Session = Depends(get_session)) -> None:
    kb.merge_nodes(session, kb.load_node(session, node_id), kb.load_node(session, body.into_id))


@router.patch("/points/{point_id}")
def patch_point(point_id: str, body: PointPatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    point = kb.load_point(session, point_id)
    if body.stale is True:
        raise ValueError("过时由机器根据新一手文章来标，读者只能去掉标记")
    kb.patch_point(session, point, facet=body.facet, starred=body.starred, stale=body.stale)
    return kb.point_dict(
        point,
        session.get(Item, point.item_id) if point.item_id else None,
        places=kb.point_places(session, [point.id]).get(point.id),
    )


@router.get("/cases")
def get_cases(
    session: Session = Depends(get_session), limit: int = Query(12, ge=1, le=100), team: str = ""
) -> dict[str, Any]:
    return kb.cases(session, limit=limit, team=team)


@router.get("/cases/{case_id}")
def get_case(case_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    return kb.case_detail(session, _load_case(session, case_id))


@router.patch("/cases/{case_id}")
def patch_case(case_id: str, body: CasePatch, session: Session = Depends(get_session)) -> dict[str, Any]:
    case = _load_case(session, case_id)
    kb.patch_case(session, case, status=body.status, starred=body.starred)
    return kb.case_detail(session, case)


@router.get("/docs")
def get_docs(session: Session = Depends(get_session)) -> dict[str, Any]:
    return docs.listing(session)


@router.get("/docs/{doc_id}")
def get_doc(doc_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    doc = session.get(KbDoc, doc_id)
    if doc is None:
        raise LookupError("成稿不存在")
    return docs.detail(session, doc)


@router.get("/authors")
def get_authors(session: Session = Depends(get_session)) -> dict[str, Any]:
    return {"authors": kb.authors(session)}


# -- what the machine proposes -----------------------------------------------------------
@router.post("/proposals/{proposal_id}/apply")
def apply_proposal(proposal_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """Do what the proposal says: split a crowded category, fold, rename or remove a sub-category."""
    proposal = kb.load_proposal(session, proposal_id)
    kb.apply_proposal(session, proposal)
    return kb.proposal_dict(proposal, session)


@router.post("/proposals/{proposal_id}/dismiss")
def dismiss_proposal(proposal_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    """The reader says no. The branch is left alone for a month before the machine proposes again."""
    proposal = kb.load_proposal(session, proposal_id)
    kb.dismiss_proposal(session, proposal)
    return kb.proposal_dict(proposal, session)
