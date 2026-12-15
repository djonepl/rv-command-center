"""Shopping list cache: the last list contents read from Home Assistant, kept across restarts.

When Home Assistant cannot be reached the last known list is still served (marked stale), never
an empty one. Keys: "list:<todo entity>" and "categories".
"""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base


class ShoppingCache(Base):
    __tablename__ = "shopping_cache"

    key: Mapped[str] = mapped_column(String(300), primary_key=True)
    data: Mapped[Any] = mapped_column(JsonType, default=dict)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
