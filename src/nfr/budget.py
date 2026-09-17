"""Attempt budgets include failures and reserve before any external request."""

from time import monotonic


class BudgetExceeded(RuntimeError):
    pass


class RequestBudget:
    def __init__(self, limits, seconds, clock=monotonic):
        if seconds <= 0 or any(n < 0 for n in limits.values()):
            raise ValueError("invalid budget")
        self.limits = dict(limits)
        self.counts = dict.fromkeys(limits, 0)
        self.clock = clock
        self.deadline = clock() + seconds

    def reserve(self, provider):
        if self.clock() >= self.deadline:
            raise BudgetExceeded("time budget exhausted")
        if self.counts[provider] >= self.limits[provider]:
            raise BudgetExceeded(f"{provider} attempt budget exhausted")
        self.counts[provider] += 1
