"""The tables of 成果: decks and their slides. ``app.models`` re-exports every table."""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    Boolean,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base.db import Base
from app.base.utils import new_id
from app.models.base import TimestampMixin


class Deck(TimestampMixin, Base):
    """One uploaded PowerPoint template and the pages made from it, in order."""

    __tablename__ = "decks"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(200), default="")
    # The name the template was uploaded under; the file itself is kept under the data directory.
    template_name: Mapped[str] = mapped_column(Text, default="")
    # What the template holds, read once when it was uploaded: page size, layouts, theme colours and fonts.
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    # Whether the pages the template came with stay in the exported file, ahead of the generated ones.
    keep_template_slides: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    slides: Mapped[list[Slide]] = relationship(
        back_populates="deck", cascade="all, delete-orphan", order_by="Slide.position", lazy="selectin"
    )


class Slide(TimestampMixin, Base):
    """One page of a deck: the question it answers, the content chosen for it and the run that made it."""

    __tablename__ = "slides"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=new_id)
    deck_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("decks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    # What the reader asked to change when the page was made again; empty for a first version.
    instruction: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="completed", nullable=False, index=True)
    # queued | running | completed | failed | cancelled
    error: Mapped[str] = mapped_column(Text, default="")
    # The page in a form both the preview and the PowerPoint writer draw from (``services/slides/spec.py``).
    spec: Mapped[dict] = mapped_column(JSON, default=dict)
    # The documents the page cites, numbered as in its text.
    sources: Mapped[list] = mapped_column(JSON, default=list)
    run_id: Mapped[str | None] = mapped_column(String(26))
    mode: Mapped[str] = mapped_column(String(8), default="")  # demo | live
    # What the reader should check before showing the page, e.g. ``unverified_values``.
    flags: Mapped[list] = mapped_column(JSON, default=list)

    deck: Mapped[Deck] = relationship(back_populates="slides")
