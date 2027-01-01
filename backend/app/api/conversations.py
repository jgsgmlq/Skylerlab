"""Conversations with no one article to read along with: over the whole library (``context_type`` empty) or over
one card. ``current`` is the newest conversation of a context, so the chat column opens where it left off; a new
one starts with ``POST /api/conversations``."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api import get_services, get_session
from app.api.tutor import _message_dict
from app.base.utils import iso
from app.models import Conversation
from app.schemas.me import (
    ConversationMessages,
    ConversationsResponse,
    CurrentConversation,
)
from app.services import conversations as conversation_service

router = APIRouter(prefix="/conversations", tags=["conversations"])
routers = [router]


def _conversation_dict(conversation: Conversation, session: Session | None = None) -> dict[str, Any]:
    return {
        "id": conversation.id,
        "context_type": conversation.context_type,
        "context_id": conversation.context_id,
        "context_label": (
            conversation_service.context_ref(session, conversation.context_type, conversation.context_id)
            if session is not None and conversation.context_type
            else ""
        ),
        "title": conversation.title,
        "created_at": iso(conversation.created_at),
        "updated_at": iso(conversation.updated_at),
    }


class CreateRequest(BaseModel):
    context_type: str | None = None  # None (the library) | card
    context_id: str | None = None


class MessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


@router.get("/current", response_model=CurrentConversation)
def current(
    context_type: str | None = None,
    context_id: str | None = None,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    conversation = conversation_service.latest(session, context_type, context_id)
    messages = conversation_service.list_messages(session, conversation.id) if conversation else []
    return {
        "conversation": _conversation_dict(conversation, session) if conversation else None,
        "messages": [_message_dict(row) for row in messages],
    }


@router.get("", response_model=ConversationsResponse)
def listing(session: Session = Depends(get_session), limit: int = 50) -> dict[str, Any]:
    """Every conversation that was talked in, newest first: for 「我的 › 对话」."""
    return {"conversations": conversation_service.listing(session, limit=limit)}


@router.post("", status_code=201)
def create(body: CreateRequest, session: Session = Depends(get_session)) -> dict[str, Any]:
    conversation = conversation_service.create(session, body.context_type, body.context_id)
    return {"conversation": _conversation_dict(conversation, session)}


@router.get("/{conversation_id}/messages", response_model=ConversationMessages)
def messages(conversation_id: str, session: Session = Depends(get_session)) -> dict[str, Any]:
    conversation = conversation_service.get(session, conversation_id)
    return {
        "conversation": _conversation_dict(conversation, session),
        "messages": [_message_dict(row) for row in conversation_service.list_messages(session, conversation.id)],
    }


@router.post("/{conversation_id}/messages", status_code=201)
def send(
    conversation_id: str,
    body: MessageRequest,
    services=Depends(get_services),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    conversation = conversation_service.get(session, conversation_id)
    message = conversation_service.chat(services, session, conversation, body.content)
    return {"conversation_id": conversation.id, "message": _message_dict(message)}
