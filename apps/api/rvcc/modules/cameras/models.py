"""Camera snapshots: the last image retrieved for each camera, and what is known about its age.

Four times are kept apart, because a successful download does not mean a new picture was taken:
- thumbnail_at: when the camera took the picture, as the Blink integration reports it (the `ts`
  of its thumbnail URL). The only capture time shown as such.
- retrieved_at: the last time RV Central downloaded the image from Home Assistant.
- image_changed_at: the last time the downloaded bytes were different from the previous ones.
- capture_requested_at: the last manual "take a new snapshot" request, with its outcome.
The time Home Assistant last updated the entity (metadata) is read from the shared HA cache.
"""

from datetime import datetime

from sqlalchemy import DateTime, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from rvcc.db import Base


class CameraSnapshot(Base):
    __tablename__ = "camera_snapshots"

    entity_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    content_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thumbnail_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retrieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    image_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    capture_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    capture_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    capture_result: Mapped[str | None] = mapped_column(String(24), nullable=True)  # pending, new_image, no_new_image, failed
    capture_message: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
