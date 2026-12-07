"""The owner's rule (2026-12-07): "Do not allow bets more than 3 days in the future".

Paper strategies (``nfr.paper_demo.reference_eligibility``, used by ``ssd-paper-ev``,
``ssd-paper-ev-best`` and ``ssd-paper-maker``) and real money (``nfr.live.limits``) each apply it.
"""

from datetime import UTC, datetime, timedelta

import pytest

from nfr import paper_demo
from nfr.live import limits
from tests.test_paper_demo import qualifying_row

pytestmark = pytest.mark.start_window
NOW = datetime(2026, 9, 18, 12, 5, tzinfo=UTC)


def test_the_window_is_three_days_for_paper_and_real_money():
    assert paper_demo.PAPER_MAX_TIME_TO_START == timedelta(days=3)
    assert limits.LIVE_MAX_TIME_TO_START == timedelta(days=3)


@pytest.mark.parametrize(
    ("ahead", "allowed"),
    [
        (timedelta(hours=2), True),
        (timedelta(days=3), True),
        (timedelta(days=3, minutes=1), False),
        (timedelta(days=13), False),
    ],
)
def test_paper_entry_only_within_three_days_of_the_start(ahead, allowed):
    start = (NOW + ahead).isoformat()
    reason = paper_demo.reference_eligibility(qualifying_row(scheduled_start=start), NOW)
    if allowed:
        assert reason is None
    else:
        assert reason == "event starts more than 3 days ahead"
    decision = paper_demo.assess_row(qualifying_row(scheduled_start=start), now=NOW)
    assert decision.qualified is allowed
