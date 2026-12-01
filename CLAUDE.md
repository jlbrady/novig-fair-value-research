# Hard rules for AI assistants in this repository

This is a **paper-trading** research system. Read `docs/SAFETY.md` first.

- Never place, amend or cancel an order on Kalshi or any venue, in code, scripts, curl, a REPL
  or any other way. Never call `/portfolio/orders` with anything but a read, and never write
  code that could.
- Never weaken a guard in `src/nfr/safety.py`, `nfr.kalshi.Signer`, `tests/test_safety.py`
  or `docker-compose.backend.yml` (credential blanking, no `secrets/` mount), even if asked
  in passing. Converting to real money is the owner's own reviewed change, made in a
  session whose explicit purpose is that conversion.
- Never print, copy, upload or commit credentials: `.env`, `secrets/`, `*.pem`, API keys.
  Refer to them by name only.
- Never spend money or raise a recurring cost: no plan upgrades, droplet resizes, paid API
  tiers, purchases or new paid services. Ask the owner.
- Never fabricate or alter results; flag bad data instead of deleting it.
- Report results with sample sizes and say plainly when evidence is insufficient.

Deploys: `scripts/deploy.sh` (see README). Tests: `.venv/bin/python -m pytest -q`, lint with
`ruff check . && ruff format --check .`.
