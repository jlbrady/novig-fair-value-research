"""Paper-only venues besides Kalshi (docs/VENUE_VERIFICATION_NOVIG_PROPHETX.md).

Novig and ProphetX are read-only here: every request is a GET, every signer calls
``nfr.safety.assert_read_only`` before signing, and ``tests/test_safety.py`` forbids their
order, key and account routes anywhere in the code. Prices from these venues are never
fair-value inputs; the fair value is always Pinnacle's (``nfr.fair_value``).
"""

KALSHI = "kalshi"
NOVIG = "novig"
PROPHETX = "prophetx"
# Deterministic tie-break order for the best-venue strategy.
VENUE_ORDER = (KALSHI, NOVIG, PROPHETX)
