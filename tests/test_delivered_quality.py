"""A finished download must report what arrived, not what was requested.

Drives the real finish handlers with the files streamrip would have left
behind, using a stand-in for the GTK side.
"""

import inspect
import os
import types

import pytest

import audio_samples

try:
    import Auryn
except Exception as exc:  # pragma: no cover
    pytest.skip(f"Auryn module unavailable: {exc}", allow_module_level=True)

App = Auryn.AurynApp
TIDAL_ALBUM = "https://tidal.com/browse/album/1"

_REAL_METHODS = (
    "_finish_full_success", "_finish_with_warnings", "_check_delivered_quality",
    "_downloaded_audio_files", "_snapshot_dest_audio", "_snapshot_dest_dirs",
    "_detect_new_folder", "_organize_download", "_organize_album",
    "_quality_folder_label", "_collect_files", "_execute_moves",
    "_cleanup_empty_dirs",
)


def _app(base, *, url=TIDAL_ALBUM, quality="4"):
    s = types.SimpleNamespace(
        logs=[], statuses=[], meta={}, history=[], queue=[],
        progress_bar=types.SimpleNamespace(set_fraction=lambda _f: None),
        _config={"organize_library": True},
        _dest_folder=str(base), _active_url=url, _active_quality=quality,
        _active_is_playlist=False, _album_meta=None, _quality_downgraded=False,
        _current_history_entry=None, _current_queue_item=None,
        _streamrip_signal_summary=lambda: "", _log_error_summary=lambda: None,
    )
    s._log = lambda text="", tag=None: s.logs.append(text)
    s._set_status = lambda text, style="info": s.statuses.append(text)
    s._set_meta = lambda key, value, **_kw: s.meta.update({key: value})
    s._history_set_status = (
        lambda _entry, status, folder=None: s.history.append(status))
    s._queue_set_status = lambda _item, status: s.queue.append(status)
    for name in _REAL_METHODS:
        method = getattr(App, name)
        if not isinstance(inspect.getattr_static(App, name), staticmethod):
            method = method.__get__(s, App)
        setattr(s, name, method)
    s._dest_dirs_snapshot = s._snapshot_dest_dirs(s._dest_folder)
    s._dest_audio_snapshot = s._snapshot_dest_audio(s._dest_folder)
    return s


def _album(base, **tracks):
    folder = base / "Artist - Album (2024) [MP4] [24B-44100kHz]"
    folder.mkdir()
    for name, data in tracks.items():
        ext = "m4a" if data[4:8] == b"ftyp" else "flac"
        (folder / f"{name}.{ext}").write_bytes(data)


def _paths(base):
    return sorted(os.path.relpath(os.path.join(root, f), base).replace(os.sep, "/")
                  for root, _dirs, files in os.walk(base) for f in files)


def test_tidal_max_delivering_aac_is_a_warning_not_a_success(tmp_path):
    s = _app(tmp_path)
    _album(tmp_path, one=audio_samples.aac(), two=audio_samples.aac())
    s._finish_full_success()

    assert s._quality_downgraded
    assert s.history == s.queue == ["Warning"]
    assert not any("complete" in text.lower() for text in s.statuses)
    assert s.meta["Album Quality"] == "AAC 44.1 kHz"
    assert "did not deliver lossless audio for 2 of 2" in "".join(s.logs)
    assert _paths(tmp_path) == [
        "Artist/Album/AAC/one.m4a", "Artist/Album/AAC/two.m4a"]


def test_one_aac_track_in_a_flac_album_is_caught(tmp_path):
    s = _app(tmp_path)
    _album(tmp_path, one=audio_samples.flac(24, 96000), two=audio_samples.aac())
    s._finish_full_success()

    assert s._quality_downgraded
    log = "".join(s.logs)
    assert "1 of 2" in log and "two.m4a: AAC" in log
    assert all(p.startswith("Artist/Album/Mixed (AAC + FLAC)/")
               for p in _paths(tmp_path))


def test_hires_flac_is_labelled_with_its_real_rate(tmp_path):
    s = _app(tmp_path)
    _album(tmp_path, one=audio_samples.flac(24, 192000))
    s._finish_full_success()

    assert not s._quality_downgraded
    assert s.history == ["Completed"]
    assert s.meta["Album Quality"] == "FLAC 24-bit / 192 kHz"
    assert _paths(tmp_path) == ["Artist/Album/FLAC (24B-192000kHz)/one.flac"]


def test_cd_quality_for_a_hires_request_is_reported_but_still_lossless(tmp_path):
    s = _app(tmp_path)
    _album(tmp_path, one=audio_samples.flac(16, 44100))
    s._finish_full_success()

    assert s.history == ["Completed"]
    assert "Hi-res was requested" in "".join(s.logs)
    assert _paths(tmp_path) == ["Artist/Album/FLAC (16B-44100kHz)/one.flac"]


def test_aac_is_fine_when_a_lossy_tier_was_requested(tmp_path):
    s = _app(tmp_path, quality="1")
    _album(tmp_path, one=audio_samples.aac())
    s._finish_full_success()
    assert not s._quality_downgraded
    assert s.history == ["Completed"]


def test_soundcloud_mp3_is_never_a_downgrade(tmp_path):
    s = _app(tmp_path, url="https://soundcloud.com/a/b")
    (tmp_path / "song.mp3").write_bytes(b"\xff\xfb\x90\x00" + bytes(64))
    s._finish_full_success()
    assert not s._quality_downgraded
    assert s.meta["Album Quality"] == "MP3"


def test_single_track_in_destination_root_is_checked(tmp_path):
    # An older AAC file already there must not be blamed on this download.
    (tmp_path / "old.m4a").write_bytes(audio_samples.aac())
    s = _app(tmp_path)
    (tmp_path / "new.m4a").write_bytes(audio_samples.aac())
    s._finish_full_success()

    assert s._quality_downgraded
    log = "".join(s.logs)
    assert "1 of 1" in log and "old.m4a" not in log


def test_partial_download_is_checked_too(tmp_path):
    s = _app(tmp_path)
    _album(tmp_path, one=audio_samples.aac())
    s._finish_with_warnings()
    assert s._quality_downgraded
    assert s.history == ["Warning"]


def test_unreadable_file_is_reported_and_not_given_specs(tmp_path):
    s = _app(tmp_path)
    _album(tmp_path, one=b"broken download")
    s._finish_full_success()
    assert "Could not read the audio format of 1" in "".join(s.logs)
    assert "Album Quality" not in s.meta
    assert _paths(tmp_path) == ["Artist/Album/FLAC/one.flac"]


def test_nothing_new_is_not_reported_as_verified(tmp_path):
    s = _app(tmp_path)
    s._finish_full_success()
    assert "No new audio files found" in "".join(s.logs)
    assert s.meta == {}
