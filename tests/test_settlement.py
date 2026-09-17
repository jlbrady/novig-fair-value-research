import json
from decimal import Decimal as D
from pathlib import Path

import pytest
from pydantic import ValidationError

from nfr.domain import SettlementReview
from nfr.replay import replay
from nfr.settlement import payout_bounds

FIXTURE = Path("tests/fixtures/sharp_moves_first.json")


def reviewed(**changes):
    data = json.loads(FIXTURE.read_text())["review"]["settlement_review"]
    data.update(changes)
    return SettlementReview.model_validate(data)


def test_binary_and_extreme_exception_bounds():
    assert payout_bounds(D(".6"), reviewed()) == (D(".6"), D(".6"))
    assert payout_bounds(
        D(".6"), reviewed(disposition="BOUNDED", exceptional_probability_upper=1)
    ) == (0, 1)
    assert payout_bounds(
        D(".6"), reviewed(disposition="BOUNDED", exceptional_probability_upper=D(".1"))
    ) == (D(".54"), D(".64"))


@pytest.mark.parametrize(
    "change",
    [
        {"terms_hash": ""},
        {"provider_rules_hash": ""},
        {"evidence": ""},
        {"reviewed": False},
        {"disposition": "UNRESOLVED"},
        {"disposition": "BOUNDED", "exceptional_probability_upper": None},
    ],
)
def test_missing_evidence_is_unscored(change):
    assert payout_bounds(D(".6"), reviewed(**change)) is None


@pytest.mark.parametrize("upper", ["NaN", "-.01", "1.01"])
def test_invalid_exception_upper_rejected(upper):
    with pytest.raises(ValidationError):
        reviewed(disposition="BOUNDED", exceptional_probability_upper=upper)


def test_binary_review_cannot_hide_exception_risk():
    with pytest.raises(ValidationError):
        reviewed(exceptional_probability_upper=D(".1"))


@pytest.mark.parametrize("document", ["terms_document", "provider_rules_document"])
def test_changed_document_invalidates_mapping(tmp_path, document):
    fixture = json.loads(FIXTURE.read_text())
    fixture[document] += " changed terms"
    path = tmp_path / "changed.json"
    path.write_text(json.dumps(fixture))
    assert all(r["decision"] == "NO_TRADE" and not r["mapping"].validated for r in replay(path))


def test_unknown_settlement_does_not_report_binary_edge_as_economic_edge(tmp_path):
    fixture = json.loads(FIXTURE.read_text())
    del fixture["review"]["settlement_review"]
    path = tmp_path / "unknown.json"
    path.write_text(json.dumps(fixture))
    record = replay(path)[0]
    assert record["conditional_binary_edge"] > 0
    assert record["raw_edge"] is None
    assert record["estimated_net_edge"] is None
    assert record["expected_payout_bounds"] is None
    assert record["decision"] == "NO_TRADE"
    assert "UNRESOLVED_SETTLEMENT" in record["reasons"]


def test_worst_case_exception_bound_eliminates_synthetic_candidate(tmp_path):
    fixture = json.loads(FIXTURE.read_text())
    fixture["review"]["settlement_review"].update(
        disposition="BOUNDED",
        exceptional_probability_upper=".5",
        evidence="SYNTHETIC regression: conservative upper bound, not empirical evidence",
    )
    path = tmp_path / "bounded.json"
    path.write_text(json.dumps(fixture))
    record = replay(path)[0]
    assert record["mapping"].validated
    assert record["conditional_binary_edge"] > 0
    assert record["estimated_net_edge"] < 0
    assert record["decision"] == "NO_TRADE"
    assert record["edge_basis"] == "conservative_expected_payout_lower_bound"
