from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ffkit.audio.defaults import (
    DEFAULT_SILENCE_PADDING,
    DEFAULT_SILENCE_THRESHOLD_DB,
    DEFAULT_TRIM_MIN_DURATION,
    LOUDNORM_MAX_LUFS,
    LOUDNORM_MIN_LUFS,
    MAX_SILENCE_PADDING,
    MIN_LIMITER_CEILING_DB,
    MIN_SILENCE_THRESHOLD_DB,
)

# Level that a silence threshold is relative to: digital full scale or the loudest window.
type SilenceReference = Literal["full_scale", "peak"]


class Effects(BaseModel):
    """Audio processing options applied to the original source."""

    model_config = ConfigDict(frozen=True, allow_inf_nan=False)

    gain_db: float = 0
    normalize_lufs: float | None = Field(default=None, ge=LOUDNORM_MIN_LUFS, le=LOUDNORM_MAX_LUFS)
    trim_start: float = Field(default=0, ge=0)
    trim_end: float | None = Field(default=None, gt=0)
    trim_silence: bool = False
    silence_threshold_db: float = Field(
        default=DEFAULT_SILENCE_THRESHOLD_DB,
        ge=MIN_SILENCE_THRESHOLD_DB,
        le=0,
    )
    silence_threshold_reference: SilenceReference = "full_scale"
    silence_padding: float = Field(default=DEFAULT_SILENCE_PADDING, ge=0, le=MAX_SILENCE_PADDING)
    silence_min_duration: float = Field(default=DEFAULT_TRIM_MIN_DURATION, ge=0)
    limiter_ceiling_db: float | None = Field(
        default=None,
        ge=MIN_LIMITER_CEILING_DB,
        le=-0.1,
    )

    @model_validator(mode="after")
    def _validate_trim(self) -> Self:
        if self.trim_end is not None and self.trim_end <= self.trim_start:
            raise ValueError("Trim end must be later than start")
        return self

    def replace(self, **changes: object) -> Self:
        """Return a validated copy with the given fields changed."""
        return self.model_validate({**self.model_dump(), **changes})
