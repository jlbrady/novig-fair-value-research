from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

D = Decimal


def utc(value: str | datetime) -> datetime:
    dt = datetime.fromisoformat(value) if isinstance(value, str) else value
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    return dt.astimezone(UTC)


class Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", validate_default=True)


class SettlementReview(Model):
    terms_url: str = ""
    terms_hash: str = ""
    provider_rules_url: str = ""
    provider_rules_hash: str = ""
    disposition: Literal["UNRESOLVED", "VERIFIED_BINARY", "BOUNDED"] = "UNRESOLVED"
    reviewed: bool = False
    evidence: str = ""
    # Upper bound for ALL states where provider and venue settlement/conditioning differ.
    exceptional_probability_upper: Decimal | None = Field(default=None, ge=0, le=1)

    @field_validator("terms_hash", "provider_rules_hash")
    @classmethod
    def digest(cls, value):
        if value and (len(value) != 64 or any(c not in "0123456789abcdef" for c in value)):
            raise ValueError("SHA256 digest required")
        return value

    @model_validator(mode="after")
    def binary_has_no_exceptions(self):
        if self.disposition == "VERIFIED_BINARY" and self.exceptional_probability_upper != 0:
            raise ValueError("binary review must explicitly establish zero settlement mismatch")
        return self

    @property
    def usable(self):
        return bool(
            self.reviewed
            and self.terms_url
            and self.terms_hash
            and self.provider_rules_url
            and self.provider_rules_hash
            and self.evidence.strip()
            and self.disposition != "UNRESOLVED"
            and self.exceptional_probability_upper is not None
        )


class Event(Model):
    sport: str = "americanfootball"
    league: str = "NFL"
    scheduled_start: datetime
    home_team: str
    away_team: str
    period: str = "FULL_GAME"
    rules: str = "INCLUDING_OVERTIME"

    @field_validator("scheduled_start")
    @classmethod
    def timestamp(cls, v):
        return utc(v)

    @model_validator(mode="after")
    def teams(self):
        if (
            not self.home_team.strip()
            or not self.away_team.strip()
            or self.home_team == self.away_team
        ):
            raise ValueError("distinct named teams required")
        return self

    @property
    def canonical_event_id(self):
        return sha256(self.model_dump_json().encode()).hexdigest()[:24]


class Market(Model):
    event: Event
    market_type: str = "MONEY"
    period: str = "FULL_GAME"
    participant_id: str | None = None
    strike: Decimal | None = None

    @property
    def key(self):
        return sha256(self.model_dump_json().encode()).hexdigest()[:24]


class Quote(Model):
    market: Market
    provider: str = "the_odds_api"
    source: str
    provider_event_id: str
    provider_market_id: str = "h2h"
    provider_outcome_id: str | None = None
    side: str
    odds_decimal: Decimal
    raw_odds: Decimal | None = None
    odds_format: str = "decimal"
    source_family: str | None = None
    provider_freshness_age_seconds: Decimal | None = None
    provider_received_monotonic_ns: int | None = None
    observed_refresh_timestamp: datetime | None = None
    freshness_basis: str = "provider_last_update"
    provider_metadata: dict = {}
    source_timestamp: datetime | None
    timestamp_kind: str = "provider_market_last_update"
    received_timestamp: datetime
    processed_timestamp: datetime
    is_live: bool = False
    status: str = "OPEN"
    raw_payload_id: str

    @field_validator(
        "source_timestamp",
        "received_timestamp",
        "processed_timestamp",
        "observed_refresh_timestamp",
    )
    @classmethod
    def timestamps(cls, v):
        return utc(v) if v is not None else None

    @field_validator("odds_decimal")
    @classmethod
    def odds(cls, v):
        if not v.is_finite() or v <= 1:
            raise ValueError("decimal odds must be finite and > 1")
        return v


class Mapping(Model):
    market: Market
    kalshi_series_ticker: str
    kalshi_event_ticker: str
    kalshi_market_ticker: str
    yes_side: str
    rules_hash: str
    settlement_review: SettlementReview = Field(default_factory=SettlementReview)
    semantics_validated: bool = False
    validated: bool
    version: str = "kalshi-reviewed-v2"
    reason: str


class BookState(StrEnum):
    UNKNOWN = "UNKNOWN"
    INITIALIZING = "INITIALIZING"
    READY = "READY"
    STALE = "STALE"
    DISCONNECTED = "DISCONNECTED"
    INVALID = "INVALID"


class BookLevel(Model):
    side: str
    price: Decimal
    contracts: Decimal


class OwnOrder(Model):
    id: str
    market_ticker: str
    outcome_side: str
    book_side: str
    status: str
    remaining_contracts: Decimal


class Fill(Model):
    id: str
    order_id: str
    market_ticker: str
    outcome_side: str
    contracts: Decimal
    price_dollars: Decimal
    created_at: datetime
    fee_dollars: Decimal | None = None


class FairValue(Model):
    market: Market
    side: str
    probability: Decimal
    uncertainty: Decimal
    source_probabilities: dict[str, Decimal]
    source_ages: dict[str, Decimal]
    quotes: tuple[Quote, ...]
    method: str = "proportional-v1/equal-fresh-sources"
    valid: bool
    reason: str
    # Same side's probability under each standard two-way de-vig, averaged over sources, and
    # the least favourable of them. Proportional de-vig over-weights longshots; a trade that is
    # profitable only under one method is not strictly profitable.
    method_probabilities: dict[str, Decimal] = {}
    robust_probability: Decimal | None = None
