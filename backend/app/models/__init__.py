"""Every table, by the domain that writes it (ADR 0014; `docs/specs/B4-底座与编排.md`). ``from app.models import Item``
keeps working: this package re-exports the six files. Dates are naive UTC (``app.base.utils.utcnow``); JSON columns
hold provider payloads and structured LLM output that does not warrant dedicated tables. Any module may import
these; nobody but the owner writes them through anything but the owner's services."""

from app.base.db import Base  # noqa: F401  re-exported: most modules still take it from here
from app.base.utils import new_id, utcnow  # noqa: F401
from app.models.base import *  # noqa: F401,F403
from app.models.collect import *  # noqa: F401,F403
from app.models.knowledge import *  # noqa: F401,F403
from app.models.me import *  # noqa: F401,F403
from app.models.research import *  # noqa: F401,F403
from app.models.studio import *  # noqa: F401,F403
