# Repository instructions

ffkit is a typed Python 3.14+ library for FFmpeg audio, with optional logging and CLI extras. Use the project environment through `uv`.

## Read by task

Open the guides for the paths you change. Read the package guide before its audio, CLI, or logging guide. For mirrored tests, also read the corresponding source guides. Treat changes under `docs/agents/` as changes to the paths they mirror.

| Working in | Read |
| --- | --- |
| `src/ffkit/` | [Package](docs/agents/src/ffkit/AGENTS.md) |
| `src/ffkit/audio/` | [Audio](docs/agents/src/ffkit/audio/AGENTS.md) |
| `src/ffkit/cli/`, `.env.example` | [CLI](docs/agents/src/ffkit/cli/AGENTS.md) |
| `src/ffkit/logs/` | [Logging](docs/agents/src/ffkit/logs/AGENTS.md) |
| `tests/` | [Tests](docs/agents/tests/AGENTS.md) |
| `docs/`, `properdocs.yml`, `README.md`, `.env.example` | [Documentation](docs/agents/docs/AGENTS.md) |
| `.github/`, `.pre-commit-config.yaml`, releases | [CI and releases](docs/agents/.github/AGENTS.md) |

## Workflow

- Check `git status` before edits. Preserve user changes and keep `.env` and secrets untracked.
- Set up with `uv sync --all-groups --locked`. Run `uv run poe check` after code changes and `uv run --group docs properdocs build --strict` after documentation, `properdocs.yml`, or public docstring changes. Report checks run or skipped and why.
- Use non-rewriting checks for verification. Run formatters and fixes only when intentionally editing. Ruff pre-commit hooks can rewrite files. Preserve coverage, checks, and import contracts. Explain necessary suppressions inline. See [Poe tasks](pyproject.toml) for individual checks.
- Leave commits and amendments to the user. After verifying a self-contained part, pause with a one-line English Conventional Commit message. Resume when asked.

## Dependencies

- Keep runtime dependencies minimal, direct, and compatible with the widest supported lower bounds. Put library dependencies in `[project].dependencies`, outer-layer dependencies in their extras and `dev`, and tools in `dev` or `docs`.
- Use `uv add` and `uv remove` to update the manifest and lock together. Verify with `uv sync --locked --all-groups`. Raise direct lower bounds when using newer APIs and put transitive security floors in `[tool.uv].constraint-dependencies`. Let uv manage `.venv`.

## Python and prose

- Annotate new code fully and use `X | Y` for unions. Strict MyPy with the Pydantic plugin covers `src/`, `tests/`, and `docs/`.
- Write short, factual English docs, docstrings, and comments. Use Markdown for module documentation. Package docstrings are optional. Document public classes, functions, and methods in one line where practical, without repeating signatures. Test functions, fixtures, and standard dunders are exempt. Omit private and protected docstrings when the code explains itself.
- Comment non-obvious behavior inline or immediately above its target. Put blank lines around the comment and the code it describes unless at a block boundary. Give each commented module constant or class attribute its own block. Group uncommented related definitions and separate uppercase constants from lowercase module objects.
- Separate logical steps in long functions and tests with blank lines. Keep short functions compact and use clear names and types in place of step labels. Preserve necessary tool directives. Put each multiline signature, call, or literal item on its own line with a trailing comma.
