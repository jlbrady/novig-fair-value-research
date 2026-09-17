import json
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from nfr.config import Providers, load_config
from nfr.domain import BookState, utc
from nfr.fair_value import estimate
from nfr.kalshi import Book
from nfr.mapping import match, parse_market, rules_hash
from nfr.providers import normalize
from nfr.signals import evaluate
from nfr.storage import Store


def replay(path: Path, store: Store | None = None):
    fixture = json.loads(path.read_text())
    _, risk, strategy = load_config()
    # Historical fixtures retain their original provider/scope independently of live configuration.
    provider = Providers.model_validate(fixture.get("provider_config", {}))
    if fixture.get("additional_sources"):
        provider = provider.model_copy(
            update={"bookmakers": (*provider.bookmakers, *fixture["additional_sources"])}
        )
    venue_market, yes_side, approved = parse_market(
        fixture["kalshi_market"],
        fixture["review"],
        sha256(fixture.get("terms_document", "").encode()).hexdigest(),
        sha256(fixture.get("provider_rules_document", "").encode()).hexdigest(),
    )
    book = Book(fixture["kalshi_market"]["ticker"], fixture["kalshi_market"]["event_ticker"])
    book.bootstrap_lifecycle(fixture["kalshi_market"]["status"], fixture["event_status"])
    if fixture.get("strategy_config"):
        strategy = type(strategy).model_validate(
            {**strategy.model_dump(), **fixture["strategy_config"]}
        )
    quotes, records = [], []
    ticks = {Decimal(str(p)) for p in fixture["ticks"]}
    previous_time = None
    for number, event in enumerate(fixture["events"]):
        now = utc(event["received_timestamp"])
        if previous_time and now < previous_time:
            raise ValueError("replay must follow local receipt order")
        previous_time = now
        raw_id = f"synthetic:{path.name}:{number}"
        if store:
            raw_id = store.raw(event["kind"], event.get("payload"), now, {"synthetic": True})
        if event["kind"] == "external":
            payload = event["payload"]
            owls = fixture.get("provider") == "owls_insight"
            quotes, failures = normalize(
                payload["data"] if owls else payload,
                now,
                now,
                raw_id,
                provider,
                provider="owls_insight" if owls else "the_odds_api",
                odds_format="american" if owls else "decimal",
                metadata=payload.get("meta") if owls else None,
            )
            if store:
                for q in quotes:
                    store.append("normalized/quotes", q)
                for f in failures:
                    store.append("normalized/rejections", f)
        elif event["kind"] == "snapshot":
            book.snapshot(event["payload"], now)
        elif event["kind"] == "tick":
            book.apply(event["payload"], now)
        elif event["kind"] == "disconnect":
            book.invalidate(BookState.DISCONNECTED)
        elif event["kind"] != "decision":
            raise ValueError("unknown replay event")
        if event["kind"] == "decision" and quotes:
            mapping = match(
                quotes[0].market,
                venue_market,
                fixture["kalshi_market"]["event_ticker"],
                book.market_id,
                yes_side,
                approved,
                rules_hash(fixture["kalshi_market"]),
                series_ticker=fixture["kalshi_market"]["series_ticker"],
                settlement_review=fixture["review"].get("settlement_review"),
            )
            for side in ["HOME", "AWAY"]:
                fair = estimate(quotes, side, now, risk)
                record = evaluate(fair, mapping, book, side, ticks, now, risk, strategy)
                records.append(record)
                if store:
                    store.append("derived/opportunities", record)
    return records


def replay_decision(record):
    """Recompute a recorded decision from its full inputs; not a WS continuity replay."""
    from nfr.config import Risk, Strategy
    from nfr.domain import FairValue, Mapping

    mapping = Mapping.model_validate(record["mapping"])
    book = Book(mapping.kalshi_market_ticker, mapping.kalshi_event_ticker)
    for level in record["book_levels"]:
        book.levels[level["side"]][Decimal(level["price"])] = Decimal(level["contracts"])
    book.state = BookState(record["book_state"])
    book.last_received = (
        utc(record["book_received_timestamp"]) if record["book_received_timestamp"] else None
    )
    book.bootstrap_lifecycle(record["market_status"], record["event_status"])
    return evaluate(
        FairValue.model_validate(record["fair_value"]),
        mapping,
        book,
        record["side"],
        {Decimal(p) for p in record["ticks"]},
        utc(record["timestamp"]),
        Risk.model_validate(record["risk_config"]),
        Strategy.model_validate(record["strategy_config"]),
    )
