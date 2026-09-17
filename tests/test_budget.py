import pytest

from nfr.budget import BudgetExceeded, RequestBudget


def test_attempts_reserved_before_failures_and_no_overrun():
    budget = RequestBudget({"source": 1, "venue": 2}, 10, clock=lambda: 0)
    budget.reserve("source")
    with pytest.raises(BudgetExceeded, match="source"):
        budget.reserve("source")
    assert budget.counts == {"source": 1, "venue": 0}
    budget.reserve("venue")


def test_deadline_refuses_request_without_consuming_quota():
    time = [0]
    budget = RequestBudget({"source": 2}, 10, clock=lambda: time[0])
    time[0] = 10
    with pytest.raises(BudgetExceeded, match="time"):
        budget.reserve("source")
    assert budget.counts["source"] == 0
