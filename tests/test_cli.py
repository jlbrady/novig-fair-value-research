import json
import sys

from nfr import cli


def test_runner_status_does_not_fall_through_to_provider_recording(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(sys, "argv", ["kalshi-research", "runner-status", "--dry-run"])

    assert cli.main() is None

    output = json.loads(capsys.readouterr().out)
    assert output["status"] in {"idle", "never_started"}
    assert output["dry_run"] is True
