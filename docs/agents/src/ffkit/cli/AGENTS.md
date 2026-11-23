# CLI

- Keep environment and `.env` loading in `load_settings()`. `Settings` uses the `FFKIT_` prefix and `__` nesting. Empty values use defaults.
- Compose `Settings.log` from `LogSettings` (`FFKIT_LOG__*`) and `Settings.ffmpeg` from `FFmpegRuntime` (`FFKIT_FFMPEG__*`). Give every setting a `Field(description=...)` and an entry in [.env.example](../../../../../.env.example). [Settings tests](../../../../../tests/cli/test_settings.py) enforce both.
