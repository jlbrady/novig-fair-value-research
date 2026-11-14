from nfr.config import Settings
from research.live_source_check import (
    credential_status,
    summarize_ev,
    summarize_props,
)


def test_credential_status_never_exposes_values(tmp_path):
    key = tmp_path / "key.pem"
    key.write_text("not-a-real-key")
    settings = Settings(
        owls_insight_api_key="owls-secret",
        kalshi_api_key_id="kalshi-secret",
        kalshi_private_key_path=key,
    )

    status = credential_status(settings)

    assert status["owls_insight_api_key"] == "configured"
    assert status["kalshi_api_key_id"] == "configured"
    assert status["kalshi_private_key_file"] == "readable"
    assert "owls-secret" not in repr(status)
    assert "kalshi-secret" not in repr(status)


def test_missing_credentials_are_reported_without_calling_providers():
    settings = Settings(
        owls_insight_api_key="",
        kalshi_api_key_id="",
        kalshi_private_key_path=None,
        odds_api_key="",
    )
    assert credential_status(settings) == {
        "owls_insight_api_key": "missing",
        "kalshi_api_key_id": "missing",
        "kalshi_private_key_file": "missing",
        "odds_api_key": "not_configured",
    }


def test_ev_summary_distinguishes_venue_and_tradeable_signals():
    payload = {
        "success": True,
        "data": [
            {
                "opportunities": [
                    {"kind": "book", "tradeable": True},
                    {"kind": "venue", "tradeable": False},
                    {"kind": "venue", "tradeable": True},
                ]
            }
        ],
        "meta": {"freshness": {"ageSeconds": 2, "stale": False}},
    }

    assert summarize_ev(payload) == {
        "success": True,
        "events": 1,
        "opportunities": 3,
        "venue_opportunities": 2,
        "tradeable": 2,
        "freshness": {"ageSeconds": 2, "stale": False},
    }


def test_prop_summary_reports_rows_and_truncation():
    payload = {
        "success": True,
        "data": [{"opportunities": [{}]}, {"opportunities": []}],
        "meta": {"coverage": {"pinnacleProps": 2}, "truncated": False},
    }

    assert summarize_props(payload) == {
        "success": True,
        "rows": 2,
        "opportunities": 1,
        "coverage": {"pinnacleProps": 2},
        "truncated": False,
    }
