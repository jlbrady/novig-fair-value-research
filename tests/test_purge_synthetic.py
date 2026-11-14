"""The synthetic purge removes only seeded rows and keeps every live record."""

from sqlalchemy import func, select

from nfr.persistence import db
from nfr.persistence.models import DemoTradeRow, EventRow, ObservationRow, OpportunityRow
from nfr.services import record
from scripts.purge_synthetic import purge
from tests.test_services import scan_row


def test_purge_deletes_synthetic_rows_only(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'p.db'}")
    db.init_db()
    record.record_scan([scan_row(0), scan_row(1, data_environment="synthetic")])

    dry = purge()
    assert dry["observations"] == 1 and dry["events"] == 1
    purge(apply=True)

    with db.session_scope() as session:
        for model in (EventRow, ObservationRow, OpportunityRow, DemoTradeRow):
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(model)
                    .where(model.data_environment == "synthetic")
                )
                == 0
            )
        assert session.scalar(select(func.count()).select_from(ObservationRow)) == 1
