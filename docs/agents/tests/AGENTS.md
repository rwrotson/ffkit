# Tests

- Mirror `src/ffkit/` under `tests/`. [test_package.py](../../../tests/test_package.py) verifies public exports and import-time behavior in a fresh interpreter.
- Keep tests independent of order and worker. [conftest.py](../../../tests/conftest.py) clears `FFKIT_*`, changes to a temporary working directory, and restores stdlib and structlog settings. Assert only on handlers installed by the code under test.
- Run `uv run poe test` for parallel randomized tests with 95% branch coverage. Warnings are errors and each test has a 30-second timeout. `uv run poe test-fast` skips coverage. To reproduce an order-dependent failure, use `uv run pytest -p randomly --randomly-seed=<seed>`.
