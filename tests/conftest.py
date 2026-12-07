"""Shared test setup."""

from datetime import timedelta

import pytest


@pytest.fixture(autouse=True)
def _fixture_games_may_start_weeks_ahead(request, monkeypatch):
    """The shared scan fixtures (``tests.test_services.scan_row``) date their games 13-40 days
    after the scan clock, with the dates in their tickers. The owner's 3-day rule
    (``PAPER_MAX_TIME_TO_START`` and ``LIVE_MAX_TIME_TO_START``, 2026-12-07) is widened for them here; tests marked
    ``start_window`` keep the real rule (``tests/test_start_window.py``)."""

    if request.node.get_closest_marker("start_window") is None:
        from nfr import paper_demo
        from nfr.live import limits

        monkeypatch.setattr(paper_demo, "PAPER_MAX_TIME_TO_START", timedelta(days=60))
        monkeypatch.setattr(limits, "LIVE_MAX_TIME_TO_START", timedelta(days=60))


def pytest_configure(config):
    config.addinivalue_line("markers", "start_window: run with the real 3-day start window")
