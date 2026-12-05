# Hard rules for AI assistants in this repository

This is a research system with **paper trading** and an owner-gated **real-money executor**.
Read `docs/SAFETY.md` and `docs/LIVE_TRADING.md` first; server procedures are in
`docs/SERVER_OPERATIONS.md`, releases in `CHANGELOG.md` (current: v1.0.0).

- Never place, amend or cancel an order on Kalshi or any venue yourself: not in scripts, curl,
  a REPL or a test against the real API, and never by setting `LIVE_EXECUTION_ENABLED`, arming
  the switch, or creating or installing a trade key. Real money moves only when the owner arms it.
- The venue writes in code are `nfr.live.venue.KalshiTrader.create_order` and, built but switched off
  (owner request 2026-12-02, `docs/LIVE_MULTI_VENUE.md`), the IOC / fill-or-kill
  `create_order` of `nfr.live.novig_trader.NovigTrader` and
  `nfr.live.prophetx_trader.ProphetXTrader`. The one other non-GET call is the ProphetX session login of the paper price reader (`nfr.venues.prophetx`,
  owner-approved 2026-12-02; it places nothing). Never add funds on any venue (owner rule
  2026-12-02: "Strictly prohibit adding funds"). Never add another
  write call, route (cancel, amend, transfer, withdrawal, keys, subaccounts) or signer
  allow-list entry, and never loosen `nfr.live.limits`, the automatic disarms in
  `nfr.live.executor`, or the arm switch's password and token requirements, unless the owner
  asks for that specific change in a session whose explicit purpose is it.
- Never weaken a guard in `src/nfr/safety.py`, `nfr.kalshi.Signer`, `tests/test_safety.py`
  or `docker-compose.backend.yml` (credential blanking; only the executor mounts the trade key),
  even if asked in passing.
- Never print, copy, upload or commit credentials: `.env`, `secrets/`, `*.pem`, API keys.
  Refer to them by name only.
- Never spend money or raise a recurring cost: no plan upgrades, droplet resizes, paid API
  tiers, purchases or new paid services. Ask the owner.
- Never fabricate or alter results; flag bad data instead of deleting it.
- Report results with sample sizes and say plainly when evidence is insufficient.

Deploys: `scripts/deploy.sh` (it disarms real money and stops `executor runner` itself; `docs/SERVER_OPERATIONS.md` §6).
`CODE_ONLY=1 SERVICES=runner|api scripts/deploy.sh` updates api/runner without disarming; it refuses
the executor and any database-definition change. Tests: `.venv/bin/python -m pytest -q`, lint with
`ruff check . && ruff format --check .`.
