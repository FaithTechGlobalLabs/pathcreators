"""The ``model_prices`` table: what each model costs, as data with an effective-from date
(D-06, GW-12 "price table", NFR-07).

Rows are never updated in place: a price change is a new row with a later ``effective_from``,
so the price a past request was charged at stays on record (``ai_usage_records.price_ref``).
The migration seeds ``prices.DEFAULT_PRICES``.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey
from pathcreators.domain.pricing.prices import ModelPrice

PRICE_TYPE = Numeric(12, 6)


class ModelPriceRow(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "model_prices"
    __table_args__ = (
        UniqueConstraint("model", "upstream", "effective_from"),
        CheckConstraint(
            "input_usd_per_mtok >= 0 AND output_usd_per_mtok >= 0"
            " AND cache_write_usd_per_mtok >= 0 AND cache_read_usd_per_mtok >= 0",
            name="prices_not_negative",
        ),
        CheckConstraint("length(model) BETWEEN 1 AND 100", name="model_length"),
    )

    model: Mapped[str] = mapped_column(String(100))
    """Model id or ``fnmatch`` pattern (``claude-opus-5-5*``); ``*`` is the fallback."""
    upstream: Mapped[str] = mapped_column(String(64), default="*", server_default="*")
    """Upstream name or pattern this price is for (``*``: any upstream)."""
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    input_usd_per_mtok: Mapped[Decimal] = mapped_column(PRICE_TYPE)
    output_usd_per_mtok: Mapped[Decimal] = mapped_column(PRICE_TYPE)
    cache_write_usd_per_mtok: Mapped[Decimal] = mapped_column(PRICE_TYPE)
    cache_read_usd_per_mtok: Mapped[Decimal] = mapped_column(PRICE_TYPE)
    note: Mapped[str | None] = mapped_column(String(200))
    """Who changed it and why go in the audit log (``pricing.price_added``)."""

    def price(self) -> ModelPrice:
        return ModelPrice(
            model=self.model,
            upstream=self.upstream,
            effective_from=self.effective_from,
            input=self.input_usd_per_mtok,
            output=self.output_usd_per_mtok,
            cache_write=self.cache_write_usd_per_mtok,
            cache_read=self.cache_read_usd_per_mtok,
            ref=str(self.id),
        )
