from collections.abc import Iterable, Mapping
from pathlib import Path

from ffkit._ffmpeg.args import StrPath

EXTENSIONS = frozenset({".mp3", ".flac", ".wav", ".aiff", ".aif", ".m4a", ".aac", ".ogg", ".opus"})


def _is_audio(path: Path) -> bool:
    # Hidden names include macOS AppleDouble files and in-progress render outputs.
    return not path.name.startswith(".") and path.suffix.lower() in EXTENSIONS


def audio_files(paths: Iterable[StrPath]) -> list[Path]:
    """Find supported audio files under files and directories."""
    files: set[Path] = set()
    for raw in paths:
        path = Path(raw).expanduser()
        resolved = path.resolve()
        if resolved.is_dir():
            for directory, subdirectories, names in resolved.walk():
                # Hidden directories hold AppleDouble data, trash, and tool state, not tracks.
                subdirectories[:] = [name for name in subdirectories if not name.startswith(".")]

                for name in names:
                    item = directory / name
                    if _is_audio(item):
                        target = item.resolve() if item.is_symlink() else item
                        if _is_audio(target) and target.is_file():
                            files.add(target)
        elif not path.name.startswith(".") and _is_audio(resolved) and resolved.is_file():
            files.add(resolved)
    return sorted(files)


def safe_name(
    source: StrPath,
    tags: Mapping[str, str],
    *,
    index: int,
    width: int,
    extension: str = ".mp3",
) -> str:
    """Build a numbered filename from artist and title tags or the source name."""
    artist = tags.get("artist", "")
    title = tags.get("title") or Path(source).stem
    name = f"{artist} - {title}" if artist else title
    name = "".join(character if character not in "/\\:\x00" else "_" for character in name).strip()

    prefix = f"{index + 1:0{width}d}. "
    suffix = extension
    # APFS limits a single UTF-8 filename to 255 bytes.
    remaining = 255 - len(prefix.encode()) - len(suffix.encode())
    name = name.encode("utf-8")[:remaining].decode("utf-8", errors="ignore").rstrip(" .")
    return f"{prefix}{name or 'Untitled'}{suffix}"
