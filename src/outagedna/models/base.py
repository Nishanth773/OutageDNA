"""Shared Pydantic base classes."""

from pydantic import BaseModel, ConfigDict


class FrozenModel(BaseModel):
    """Immutable model used for all normalised data."""

    model_config = ConfigDict(frozen=True, extra="forbid")
