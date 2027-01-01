"""The tutor: the explainer of one item and the talk about it. It belongs to me (B8 moves it into ``me/``);
until then it stays in ``app/api/`` next to the other routers that have no package yet."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import (
    select,
)
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.base.utils import iso
from app.collect.router import load_item
from app.models import (
    Explainer,
    TutorMessage,
)
from app.schemas.me import ExplainerResponse, TutorMessages
from app.services import tutor as tutor_service

tutor = APIRouter(prefix="/items", tags=["tutor"])


# -- tutor -------------------------------------------------------------------------------
def _explainer_dict(explainer: Explainer) -> dict[str, Any]:
    return {
        "id": explainer.id,
        "item_id": explainer.item_id,
        "markdown": explainer.markdown,
        "basis": explainer.basis,
        "generated_by": explainer.generated_by,
        "model": explainer.model,
        "citations": explainer.citations or [],
        "created_at": iso(explainer.created_at),
    }


def _message_dict(message: TutorMessage) -> dict[str, Any]:
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "citations": message.citations or [],
        "meta": message.meta or {},
        "created_at": iso(message.created_at),
    }


@tutor.get("/{item_id}/explainer", response_model=ExplainerResponse)
def get_explainer(item_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    load_item(session, item_id)
    explainer = (
        session.execute(select(Explainer).where(Explainer.item_id == item_id).order_by(Explainer.created_at.desc()))
        .scalars()
        .first()
    )
    return {"explainer": _explainer_dict(explainer) if explainer else None}


class ExplainRequest(BaseModel):
    force: bool = False


@tutor.post("/{item_id}/explainer")
def create_explainer(
    item_id: str, body: ExplainRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    explainer = tutor_service.explain(services, session, item_id, force=body.force)
    return {"explainer": _explainer_dict(explainer)}


@tutor.get("/{item_id}/tutor/messages", response_model=TutorMessages)
def tutor_messages(item_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    tutor_session = tutor_service.get_or_create_session(session, item_id)
    return {
        "session_id": tutor_session.id,
        "messages": [_message_dict(row) for row in tutor_service.list_messages(session, tutor_session.id)],
    }


class ChatRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


@tutor.post("/{item_id}/tutor/messages", status_code=201)
def tutor_chat(
    item_id: str, body: ChatRequest, services=Depends(get_services), session: Session = Depends(get_session)
) -> dict[str, Any]:
    tutor_session = tutor_service.get_or_create_session(session, item_id)
    message = tutor_service.chat(services, session, tutor_session, body.content)
    return {"session_id": tutor_session.id, "message": _message_dict(message)}

routers = [tutor]
