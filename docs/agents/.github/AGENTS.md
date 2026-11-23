# CI and releases

- Keep workflow permissions minimal and actions pinned to commit SHAs. [CI](../../../.github/workflows/ci.yml) covers quality checks, Linux and macOS tests, lowest direct dependencies, package and docs builds, and security scans. Use the `lowest` job to check declared bounds and `uv run poe audit` for the locked dependency audit.
- [Release](../../../.github/workflows/release.yml) runs CI and builds artifacts. Versions are installed from GitHub tags. GitHub Pages uses the GitHub Actions source, and the `github-pages` environment must allow `v*` tags. Tagged releases deploy the site.
- Use `uv build` for distributions and `uv run cz changelog` for changelog-only updates. A release author runs `uv run cz bump` to update the version and changelog, commit, and tag.
- Use `uv run pre-commit install` to install the configured hooks and `uv run pre-commit run --all-files` to run them. [Dependabot](../../../.github/dependabot.yml) defines the dependency update schedule.
