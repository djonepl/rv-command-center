"""Atlas: the announcement library, what was said, the family, new event types and OpenAI spending."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.core.models import JsonType
from rvcc.db import Base, TimestampMixin


class Template(TimestampMixin, Base):
    """One way to say one event. Only enabled and approved ones are ever spoken."""

    __tablename__ = "atlas_templates"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Set for built-in templates only: finds them again after an update and restores their text.
    builtin_key: Mapped[str | None] = mapped_column(String(80), nullable=True, unique=True)
    builtin_hash: Mapped[str | None] = mapped_column(String(16), nullable=True)  # the shipped version it was made from
    edited: Mapped[bool] = mapped_column(Boolean, default=False)  # a built-in changed here: updates leave it alone
    event_id: Mapped[str] = mapped_column(String(80), index=True)
    category: Mapped[str] = mapped_column(String(24))
    severity: Mapped[str] = mapped_column(String(16))  # info, recovery, warning
    text: Mapped[str] = mapped_column(Text)
    placeholders: Mapped[list[str]] = mapped_column(JsonType, default=list)
    traits: Mapped[list[str]] = mapped_column(JsonType, default=list)  # humor, curiosity, enthusiasm
    conditions: Mapped[list[str]] = mapped_column(JsonType, default=list)  # only when all of these are true
    intensity: Mapped[int] = mapped_column(Integer, default=50)  # 0 plain .. 100 full Atlas
    language: Mapped[str] = mapped_column(String(8), default="en")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(16), default="approved")  # approved, pending, rejected
    source: Mapped[str] = mapped_column(String(16), default="custom")  # builtin, custom, ai
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    usage_count: Mapped[int] = mapped_column(Integer, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Activity(Base):
    """One thing Atlas chose to say, and with which template."""

    __tablename__ = "atlas_activity"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    event_id: Mapped[str] = mapped_column(String(80), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # alert, repeat, recovery, moment, family, own
    severity: Mapped[str] = mapped_column(String(16))
    alert_key: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    template_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("atlas_templates.id", ondelete="SET NULL"), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    original: Mapped[str] = mapped_column(Text)
    greeting: Mapped[bool] = mapped_column(Boolean, default=False)
    spoken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FamilyMember(TimestampMixin, Base):
    __tablename__ = "atlas_family"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(60))
    spoken_name: Mapped[str] = mapped_column(String(60), default="")  # empty = the name
    pronunciation: Mapped[str] = mapped_column(String(80), default="")  # respelling only the voice gets
    role: Mapped[str] = mapped_column(String(16), default="adult")  # adult, child, pet
    relationship: Mapped[str] = mapped_column(String(60), default="")
    language: Mapped[str] = mapped_column(String(8), default="en")
    preferences: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    position: Mapped[int] = mapped_column(Integer, default=0)
    # Who this is when they sign in, so a conversation can use their name. An account has one profile at most.
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True, unique=True)

    @property
    def said(self) -> str:
        return self.spoken_name or self.name


class ChatTurn(Base):
    """One question and its answer. Written only while conversations are kept (chat_history_days)."""

    __tablename__ = "atlas_chat_turns"
    __table_args__ = (Index("ix_atlas_chat_turns_user_id_at", "user_id", "at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("core_users.id", ondelete="CASCADE"))
    conversation_id: Mapped[uuid.UUID]
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    facts: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, default=list)
    source: Mapped[str] = mapped_column(String(8))  # voice, typed


class EventType(Base):
    """An event type seen on this RV that the built-in library has no words of its own for."""

    __tablename__ = "atlas_event_types"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    parent: Mapped[str] = mapped_column(String(80))  # the built-in event whose templates are used meanwhile
    label: Mapped[str] = mapped_column(String(160))
    # The label comes from something a person typed (a rule's name): never sent anywhere by itself.
    private: Mapped[bool] = mapped_column(Boolean, default=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    seen: Mapped[int] = mapped_column(Integer, default=0)
    # When templates may be generated for it by themselves; empty once that has been done.
    generate_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AIRequest(Base):
    """One paid request. Its worst-case cost is reserved before it is sent, and replaced by the real cost after.
    If the outcome is unknown the reservation stays counted."""

    __tablename__ = "atlas_ai_requests"
    __table_args__ = (Index("ix_atlas_ai_requests_month", "month"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    month: Mapped[str] = mapped_column(String(7))  # YYYY-MM, UTC
    day: Mapped[str] = mapped_column(String(10))
    model: Mapped[str] = mapped_column(String(80))
    event_id: Mapped[str] = mapped_column(String(80))
    trigger: Mapped[str] = mapped_column(String(16))  # auto, manual
    status: Mapped[str] = mapped_column(String(16), default="reserved")  # reserved, done, failed, unknown
    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    templates: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AtlasState(Base):
    """Small things to remember across restarts, such as whether shore power was on."""

    __tablename__ = "atlas_state"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
