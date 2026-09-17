"""Expected payout bounds; unknown exceptional settlement is never silently binary."""

from decimal import Decimal

from nfr.domain import SettlementReview


def payout_bounds(conditional_probability, review: SettlementReview):
    """Assumes conditional q on matching states; exceptional payouts may range from 0 to 1.

    The evidenced exceptional bound must cover provider conditioning differences, not
    just cancellation frequency. Both YES and NO require their own conditional q.
    """
    q = Decimal(conditional_probability)
    if not q.is_finite() or not 0 <= q <= 1:
        raise ValueError("invalid conditional probability")
    if not review.usable:
        return None
    e = review.exceptional_probability_upper
    return (1 - e) * q, q + e * (1 - q)
