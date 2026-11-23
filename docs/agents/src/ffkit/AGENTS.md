# Package

- Follow the [architecture](../../../../docs/architecture.md) and the import-linter contracts in [pyproject.toml](../../../../pyproject.toml). Import down the documented layers. In `main`, `cli`, and `logs`, import library names through `ffkit`, `ffkit.audio`, and `ffkit.audio.library`. Limit private imports to the owning package and its descendants.
- Use absolute `ffkit.` imports. Package initializers may use single-dot sibling re-exports. Keep `py.typed` in the wheel. Base third-party imports are Pydantic and NumPy.
- Keep `import ffkit` free of I/O, environment reads, logging configuration, and handlers outside its own logger. Keep the package `NullHandler`. Library modules use `logging.getLogger(__name__)`, leave logging configuration to the application, and accept settings as arguments. Only the CLI loads the environment and `.env`.
- Raise `FFKitError` subclasses for expected failures. Run FFmpeg and FFprobe through `ffkit._ffmpeg.process.run` or `iter_output` for time limits, cancellation, and error translation. Keep media-independent FFmpeg helpers in `_ffmpeg/`.
- Treat exports from `ffkit`, `ffkit.audio`, and `ffkit.audio.library` as public. Mark removals and incompatible changes with `!` or a `BREAKING CHANGE:` footer. For public API or settings changes, update `.env.example`, `README.md`, and the docs. Update source docstrings and settings fields for generated pages.
- Public functions take `StrPath` paths, keyword-only options after source and destination, and `cancelled` for long operations.
