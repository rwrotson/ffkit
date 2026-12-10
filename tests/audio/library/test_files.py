from pathlib import Path

from ffkit.audio.library import audio_files, safe_name


def test_safe_name_uses_tags_and_utf8_limit() -> None:
    song = Path("song.flac")
    assert (
        safe_name(song, {"artist": "A/B", "title": "T:Q"}, index=0, width=2) == "01. A_B - T_Q.mp3"
    )
    assert safe_name(song, {}, index=1, width=2) == "02. song.mp3"
    assert safe_name(song, {}, index=0, width=1, extension=".flac") == "1. song.flac"
    assert safe_name(song, {"title": "."}, index=0, width=1) == "1. Untitled.mp3"
    assert len(safe_name(song, {"title": "é" * 200}, index=0, width=1).encode()) <= 255


def test_audio_files_resolves_deduplicates_and_sorts(tmp_path: Path) -> None:
    folder = tmp_path / "music"
    folder.mkdir()
    one = folder / "one.FLAC"
    two = folder / "two.mp3"
    ignored = folder / "note.txt"
    for path in (one, two, ignored):
        path.write_bytes(b"x")
    found = audio_files([folder, one, tmp_path / "missing.mp3", ignored])
    assert found == [one, two]


def test_audio_files_skip_hidden_files(tmp_path: Path) -> None:
    visible = tmp_path / "song.mp3"
    hidden = [tmp_path / "._song.mp3", tmp_path / ".song.0123.tmp.mp3"]
    for path in (visible, *hidden):
        path.write_bytes(b"x")
    assert audio_files([tmp_path, *hidden]) == [visible]


def test_audio_files_skip_hidden_directories(tmp_path: Path) -> None:
    visible = tmp_path / "album" / "song.mp3"
    hidden = [tmp_path / ".AppleDouble" / "song.mp3", tmp_path / "album" / ".Trashes" / "old.mp3"]
    for path in (visible, *hidden):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")

    assert audio_files([tmp_path]) == [visible]


def test_audio_files_accept_root_inside_hidden_directory(tmp_path: Path) -> None:
    song = tmp_path / ".music" / "song.mp3"
    song.parent.mkdir()
    song.write_bytes(b"x")

    assert audio_files([song.parent]) == [song]


def test_audio_files_deduplicate_symlinks_and_skip_hidden_names(tmp_path: Path) -> None:
    song = tmp_path / "song.mp3"
    song.touch()
    alias = tmp_path / "alias.mp3"
    alias.symlink_to(song)
    hidden = tmp_path / ".hidden.mp3"
    hidden.symlink_to(song)
    broken = tmp_path / "broken.mp3"
    broken.symlink_to(tmp_path / "missing.mp3")
    hidden_target = tmp_path / ".target.mp3"
    hidden_target.touch()
    visible_alias = tmp_path / "target.mp3"
    visible_alias.symlink_to(hidden_target)

    assert audio_files([tmp_path, song, alias, hidden, broken, visible_alias]) == [song]
    assert audio_files([hidden, broken, visible_alias]) == []
