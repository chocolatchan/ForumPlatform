# Task 032.1.3 Frontend Pytest Fixture Diagnosis

## Reproduction

Command:

```bash
timeout 20s ./venv/bin/pytest -vv tests/test_frontend_e2e.py::test_frontend_static_client_delivered_via_gateway -s
```

Result: exit 124. Pytest collected the test and printed the test name, but the test body never started.

Temporary checkpoints showed:

1. Fixture entered.
2. `DatabaseSessionManager` constructed.
3. Execution blocked inside the first `async with shared_db.engine.begin()` before the `schemas` checkpoint, which follows all six `metadata.create_all` calls.

The hang is therefore in SQLite engine connection/initialization or schema creation, not Gateway routing, HTTP startup, subprocess management, or an individual assertion. `DatabaseSessionManager` installs a SQLite connect hook that attaches six schema databases and changes each attached database to WAL mode. The current evidence localizes the block to that path, but does not prove which individual `ATTACH` or `PRAGMA` call is waiting. `strace` was unavailable, so no lower-level lock trace was obtained.

The diagnostic prints were removed after reproduction. No test was disabled and no timeout was increased as a workaround.

## Status

Collection succeeds: 8 tests collected. The smallest test still times out during fixture setup. A safe corrective change requires isolating the SQLite attach/WAL initialization behavior first; none was made without stronger evidence.

## Verdict

INCONCLUSIVE.
