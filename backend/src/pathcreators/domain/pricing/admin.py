"""Price table changes from the admin screens (E12.S4, GW-12 "price table", NFR-07).

Prices are history: a change is a **new row** with an ``effective_from``, never an edit, so
every usage record keeps the price it was charged at (``ai_usage_records.price_ref``). Admins
can therefore:

* **add** a price from now or from a later date (scheduled). Back-dating is refused: requests
  already charged keep their price, and a back-dated row would make the table disagree with
  what was charged;
* **withdraw** a scheduled price, up to ``2 x metering_price_cache_seconds`` before it starts
  (a gateway may already hold it in its price cache after that). The row is marked
  ``withdrawn_at``, never deleted, so any ``price_ref`` still resolves. A price that has
  applied stays on record (add a newer one instead).

``status_of`` tells, for each row, whether it is ``in_effect`` (the latest started row for its
model and upstream), ``scheduled``, ``replaced`` or ``withdrawn``. Every change is audited
(``pricing.price_added`` / ``pricing.price_withdrawn``).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.pricing.models import ModelPriceRow
from pathcreators.domain.pricing.service import add_price

MAX_USD_PER_MTOK = Decimal("1000")
"""Far above any model we know (the dearest is $50): a bigger number is a typo."""
BACKDATE_TOLERANCE = timedelta(minutes=5)
"""How far in the past "from now" may be (clock skew, a slow form)."""
MAX_SCHEDULE_AHEAD = timedelta(days=366 * 2)
NOTE_MAX_LENGTH = 200

_MODEL_PATTERN = re.compile(r"^(\*|[A-Za-z0-9*?][A-Za-z0-9._:@*?\-\[\]]{0,99})$")
_UPSTREAM_PATTERN = re.compile(r"^(\*|[a-z0-9*?][a-z0-9_*?-]{0,63})$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class PriceError(Exception):
    """A price change the table refuses. ``message`` is plain words for admins."""

    code = "invalid_price"

    def __init__(self, message: str, *, field: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.field = field


class PriceExistsError(PriceError):
    code = "price_exists"


class PriceInEffectError(PriceError):
    code = "price_in_effect"


class PriceNotFoundError(PriceError):
    code = "not_found"


def withdrawal_cutoff() -> timedelta:
    """How close to its start a scheduled price can still be withdrawn: twice the gateways'
    price cache, so no gateway can have charged it."""
    from pathcreators.gateway.metering.settings import MeteringSettings
    from pathcreators.settings import get_settings

    return timedelta(seconds=2 * get_settings(MeteringSettings).metering_price_cache_seconds)


def _usd(value: Decimal | str | float | None, field: str, *, required: bool) -> Decimal | None:
    if value is None or value == "":
        if required:
            raise PriceError("Enter a price in US dollars per million tokens.", field=field)
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise PriceError("Enter a number, for example 3 or 0.30.", field=field) from None
    if not amount.is_finite():
        raise PriceError("Enter a number, for example 3 or 0.30.", field=field)
    if amount < 0:
        raise PriceError("A price can't be negative.", field=field)
    if amount > MAX_USD_PER_MTOK:
        raise PriceError(
            f"That is more than ${MAX_USD_PER_MTOK} per million tokens. Prices are per "
            "million tokens, not per token: check the number.",
            field=field,
        )
    if amount != amount.quantize(Decimal("0.000001")):
        raise PriceError("Use at most 6 digits after the decimal point.", field=field)
    return amount


def _required_usd(value: Decimal | str | float | None, field: str) -> Decimal:
    amount = _usd(value, field, required=True)
    if amount is None:  # _usd raised already; this keeps the type checker honest
        raise PriceError("Enter a price in US dollars per million tokens.", field=field)
    return amount


def validate_model(model: str) -> str:
    model = model.strip()
    if not _MODEL_PATTERN.fullmatch(model) or ".." in model:
        raise PriceError(
            "Use the model's id, for example claude-sonnet-4-5, or a pattern such as "
            "claude-sonnet-4-5* (* is the fallback for any model).",
            field="model",
        )
    return model


def validate_upstream(upstream: str) -> str:
    upstream = (upstream or "*").strip()
    if not _UPSTREAM_PATTERN.fullmatch(upstream):
        raise PriceError(
            "Use an upstream's name, a pattern such as bedrock-*, or * for every upstream.",
            field="upstream",
        )
    return upstream


def validate_effective_from(when: datetime | str | None, now: datetime) -> datetime:
    if when is None or when == "":
        return now
    if isinstance(when, str):
        try:
            when = datetime.fromisoformat(when.strip().replace("Z", "+00:00"))
        except ValueError:
            raise PriceError(
                "Enter a date and time, for example 2027-01-01 09:00.", field="effective_from"
            ) from None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    if when < now - BACKDATE_TOLERANCE:
        raise PriceError(
            "A price can't start in the past: requests already charged keep their price. "
            "Choose now or a later date.",
            field="effective_from",
        )
    if when > now + MAX_SCHEDULE_AHEAD:
        raise PriceError("Schedule prices at most two years ahead.", field="effective_from")
    return max(when, now)


def validate_note(note: str | None) -> str | None:
    if note is None:
        return None
    note = note.strip()
    if len(note) > NOTE_MAX_LENGTH or _CONTROL.search(note):
        raise PriceError(
            f"Keep the note to one line of at most {NOTE_MAX_LENGTH} characters.", field="note"
        )
    return note or None


async def add_validated_price(
    db: AsyncSession,
    *,
    model: str,
    upstream: str = "*",
    input_usd: Decimal | str | float | None,
    output_usd: Decimal | str | float | None,
    cache_write_usd: Decimal | str | float | None = None,
    cache_read_usd: Decimal | str | float | None = None,
    effective_from: datetime | str | None = None,
    note: str | None = None,
    actor: audit.Actor,
    now: datetime | None = None,
) -> ModelPriceRow:
    """Check every field, then add the row (with its audit entry). Raises ``PriceError``."""
    now = now or datetime.now(UTC)
    model = validate_model(model)
    upstream = validate_upstream(upstream)
    input_value = _required_usd(input_usd, "input_usd_per_mtok")
    output_value = _required_usd(output_usd, "output_usd_per_mtok")
    cache_write = _usd(cache_write_usd, "cache_write_usd_per_mtok", required=False)
    cache_read = _usd(cache_read_usd, "cache_read_usd_per_mtok", required=False)
    when = validate_effective_from(effective_from, now)
    note = validate_note(note)
    duplicate = (
        await db.execute(
            select(ModelPriceRow.id).where(
                ModelPriceRow.model == model,
                ModelPriceRow.upstream == upstream,
                ModelPriceRow.effective_from == when,
                ModelPriceRow.withdrawn_at.is_(None),
            )
        )
    ).first()
    if duplicate:
        raise PriceExistsError(
            f"{model} already has a price starting at that moment. Pick another time.",
            field="effective_from",
        )
    try:
        async with db.begin_nested():
            return await add_price(
                db,
                model=model,
                upstream=upstream,
                input_usd=input_value,
                output_usd=output_value,
                cache_write_usd=cache_write,
                cache_read_usd=cache_read,
                effective_from=when,
                note=note,
                actor=actor,
            )
    except IntegrityError:  # a concurrent add at the same moment
        raise PriceExistsError(
            f"{model} already has a price starting at that moment. Pick another time.",
            field="effective_from",
        ) from None


async def withdraw_scheduled_price(
    db: AsyncSession, price_id: uuid.UUID, *, actor: audit.Actor, now: datetime | None = None
) -> ModelPriceRow:
    """Withdraw a price that hasn't started yet (marked, never deleted). Raises
    ``PriceInEffectError`` for one that has started or starts within ``withdrawal_cutoff``,
    ``PriceNotFoundError`` for an unknown or already withdrawn id."""
    now = now or datetime.now(UTC)
    query = select(ModelPriceRow).where(ModelPriceRow.id == price_id).with_for_update()
    row = (await db.execute(query)).scalar_one_or_none()
    if row is None or row.withdrawn_at is not None:
        raise PriceNotFoundError("We can't find that price. Reload the page.")
    if row.effective_from <= now:
        raise PriceInEffectError(
            "This price has already applied, so it stays on record. Add a newer price instead."
        )
    cutoff = withdrawal_cutoff()
    if row.effective_from <= now + cutoff:
        minutes = max(1, round(cutoff.total_seconds() / 60))
        raise PriceInEffectError(
            f"This price starts in less than {minutes} minute(s), and gateways may already "
            "have loaded it. Let it start, then add a newer price."
        )
    row.withdrawn_at = now
    await db.flush()
    await audit.record(
        db,
        actor=actor,
        action="pricing.price_withdrawn",
        target_type="model_price",
        target_id=row.id,
        details={
            "model": row.model,
            "upstream": row.upstream,
            "effective_from": row.effective_from.isoformat(),
        },
    )
    return row


def status_of(rows: Sequence[ModelPriceRow], now: datetime | None = None) -> dict[uuid.UUID, str]:
    """``in_effect`` / ``scheduled`` / ``replaced`` / ``withdrawn`` per row id."""
    now = now or datetime.now(UTC)
    live = [row for row in rows if row.withdrawn_at is None]
    latest: dict[tuple[str, str], ModelPriceRow] = {}
    for row in live:
        if row.effective_from > now:
            continue
        key = (row.model, row.upstream)
        if key not in latest or row.effective_from > latest[key].effective_from:
            latest[key] = row
    in_effect = {row.id for row in latest.values()}

    def state(row: ModelPriceRow) -> str:
        if row.withdrawn_at is not None:
            return "withdrawn"
        if row.effective_from > now:
            return "scheduled"
        return "in_effect" if row.id in in_effect else "replaced"

    return {row.id: state(row) for row in rows}
