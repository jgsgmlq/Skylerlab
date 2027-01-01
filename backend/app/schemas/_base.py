"""What every response model stands on."""

from pydantic import BaseModel, ConfigDict


class Shape(BaseModel):
    """A response shape. ``extra="forbid"`` is the point: a key the model does not name is a 500 in the tests,
    not a field quietly added to what the pages read (ADR 0016). Field order is the answer's key order."""

    model_config = ConfigDict(extra="forbid")
