"""The base model's UUID primary key and timestamps, on a real Postgres."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import MetaData, String, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from pathcreators.db.base import NAMING_CONVENTION, Timestamps, UUIDPrimaryKey


class _TestBase(DeclarativeBase):
    """Separate metadata so test tables never leak into Alembic's view of the schema."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Widget(UUIDPrimaryKey, Timestamps, _TestBase):
    __tablename__ = "pc_test_widgets"
    name: Mapped[str] = mapped_column(String(50))


async def test_uuid_pk_and_timestamps(connection: AsyncConnection) -> None:
    await connection.run_sync(_TestBase.metadata.create_all)
    session = AsyncSession(bind=connection, join_transaction_mode="create_savepoint")

    widget = Widget(name="first")
    session.add(widget)
    await session.flush()
    await session.refresh(widget)

    assert isinstance(widget.id, uuid.UUID)
    assert isinstance(widget.created_at, datetime)
    assert widget.created_at.tzinfo is not None
    created = widget.updated_at

    await connection.execute(text("SELECT pg_sleep(0.01)"))
    widget.name = "renamed"
    await session.flush()
    await session.refresh(widget)
    assert widget.updated_at >= created

    # Raw SQL inserts get a UUID from the database default.
    await connection.execute(text("INSERT INTO pc_test_widgets (name) VALUES ('raw')"))
    raw = (await session.execute(select(Widget).where(Widget.name == "raw"))).scalar_one()
    assert isinstance(raw.id, uuid.UUID)
    await session.close()


def test_constraint_names_follow_convention() -> None:
    assert _TestBase.metadata.tables["pc_test_widgets"].primary_key.name == "pk_pc_test_widgets"
