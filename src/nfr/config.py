from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from nfr.domain import Model


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)
    owls_insight_api_key: SecretStr = SecretStr("")
    odds_api_key: SecretStr = SecretStr("")
    kalshi_api_key_id: SecretStr = SecretStr("")
    kalshi_private_key_path: Path | None = None
    kalshi_api_base: str = "https://external-api.kalshi.com/trade-api/v2"
    kalshi_ws_url: str = "wss://external-api-ws.kalshi.com/trade-api/ws/v2"
    data_dir: Path = Path("data")
    database_url: str = "sqlite:///data/research.db"
    api_allowed_origins: str = "http://localhost:3000"


class Providers(Model):
    primary_provider: str = "owls_insight"
    owls_sport: str = "nfl"
    owls_league: str | None = None
    event_sport: str = "americanfootball"
    canonical_rules: str = "INCLUDING_OVERTIME"
    exact_provider_league: str | None = None
    event_refresh_policy: bool = False
    event_refresh_max_age_seconds: Decimal = Field(default=120, gt=0)
    rules_confirmed: bool = False
    sport_key: str = "americanfootball_nfl"
    league: str = "NFL"
    markets: tuple[str, ...] = ("h2h",)
    bookmakers: tuple[str, ...] = ("pinnacle",)
    poll_interval_seconds: int = Field(default=10, ge=5)
    max_requests_per_run: int = Field(default=5, ge=1, le=100)


class Risk(Model):
    reference_max_age_seconds: Decimal = Field(default=90, gt=0)
    book_max_age_seconds: Decimal = Field(default=30, gt=0)
    uncertainty_floor: Decimal = Field(default=Decimal(".02"), ge=0)
    max_source_disagreement: Decimal = Field(default=Decimal(".03"), ge=0)
    min_contracts: Decimal = Field(default=1, gt=0)
    max_displayed_participation: Decimal = Field(default=Decimal(".1"), gt=0, le=1)
    max_spread_ticks: int = Field(default=2, ge=1)
    clock_tolerance_seconds: Decimal = Field(default=1, ge=0)
    live_enabled: bool = False


class Strategy(Model):
    research_normal_settlement: bool = False
    version: str = "kalshi-baseline-v2"
    mapping_version: str = "kalshi-reviewed-v2"
    fee_coefficient: Decimal = Field(default=Decimal(".07"), ge=0)
    fee_multiplier: Decimal = Field(default=1, ge=0)
    fee_type: str = "quadratic"
    balance_precision: Decimal = Field(default=Decimal(".01"), gt=0)
    fee_series_ticker: str = "UNVERIFIED"
    fee_event_ticker: str = "UNVERIFIED"
    fee_verified: bool = False
    fee_reviewed_on: date | None = None
    latency_allowance: Decimal = Field(default=Decimal(".005"), ge=0)
    adverse_selection_allowance: Decimal = Field(default=Decimal(".005"), ge=0)
    model_risk_allowance: Decimal = Field(default=Decimal(".01"), ge=0)
    required_net_edge: Decimal = Field(default=Decimal(".005"), ge=0)


def load_config(root=Path("config")):
    return tuple(
        cls.model_validate(yaml.safe_load((root / name).read_text()))
        for cls, name in [
            (Providers, "providers.yaml"),
            (Risk, "risk.yaml"),
            (Strategy, "strategies.yaml"),
        ]
    )
