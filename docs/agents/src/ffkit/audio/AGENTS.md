# Audio

- Put measurements in `analysis/`, file and stream output in `processing/`, and common audio helpers in the package root. Processing may use analysis. Keep `library/` independent of both and free of FFmpeg calls.
- Assign each new module to a layer in the [import contracts](../../../../../pyproject.toml) and [architecture](../../../../../docs/architecture.md). Keep the `analysis` and `processing` initializers empty.
- Re-export supported audio names through `ffkit.audio` and application helpers through `ffkit.audio.library`. Add the behavior to the mirrored path in `tests/audio/` and list supported additions in the [reference index](../../../../../docs/reference/index.md).
