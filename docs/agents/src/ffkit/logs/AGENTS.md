# Logging

- Keep structlog configuration opt-in through `setup_logging()`. Bridge it to stdlib with `ProcessorFormatter` and replace only handlers created by the helper.
- Preserve stderr console or JSON rendering (`FFKIT_LOG__FORMAT=json`) and rotating JSON files when `FFKIT_LOG__DIR` is set. See the full handler behavior in the [architecture](../../../../../docs/architecture.md#logging).
