"""Tests for reading the real audio format out of downloaded files."""

import pytest

import audio_samples
from core import audio_probe
from core.audio_probe import AudioFormat


def _probe(tmp_path, data, name="track.flac"):
    path = tmp_path / name
    path.write_bytes(data)
    return audio_probe.probe(str(path))


@pytest.mark.parametrize("bits,rate", [
    (16, 44100), (24, 44100), (24, 48000), (24, 96000), (24, 192000)])
def test_flac_reports_real_bit_depth_and_rate(tmp_path, bits, rate):
    fmt = _probe(tmp_path, audio_samples.flac(bits, rate))
    assert fmt == AudioFormat("FLAC", bits, rate)
    assert fmt.lossless


@pytest.mark.parametrize("mdat_first", [False, True])
def test_aac_in_m4a_is_lossy(tmp_path, mdat_first):
    fmt = _probe(tmp_path, audio_samples.aac(mdat_first=mdat_first), "t.m4a")
    assert fmt == AudioFormat("AAC", None, 44100)
    assert not fmt.lossless


def test_extension_is_never_trusted(tmp_path):
    assert _probe(tmp_path, audio_samples.aac(), "fake.flac").codec == "AAC"


def test_lossless_codecs_inside_mp4(tmp_path):
    assert _probe(tmp_path, audio_samples.flac_in_mp4(24, 192000), "t.m4a") == (
        "FLAC", 24, 192000)
    assert _probe(tmp_path, audio_samples.alac(24, 96000), "t.m4a") == (
        "ALAC", 24, 96000)


def test_id3_prefix_is_skipped(tmp_path):
    id3 = b"ID3\x04\x00\x00\x00\x00\x01\x00" + bytes(128)
    assert _probe(tmp_path, id3 + b"\xff\xfb\x90\x00") == ("MP3", None, None)
    assert _probe(tmp_path, id3 + audio_samples.flac()) == ("FLAC", 16, 44100)


@pytest.mark.parametrize("data", [
    b"", b"x", b"fLaC", b"\xff", b"<html>not audio</html>", bytes(200)])
def test_unrecognised_data_returns_none(tmp_path, data):
    assert _probe(tmp_path, data) is None


@pytest.mark.parametrize("sample", [
    audio_samples.flac(), audio_samples.aac(mdat_first=True),
    audio_samples.flac_in_mp4(), audio_samples.alac()])
def test_truncated_files_never_raise(tmp_path, sample):
    for length in range(len(sample)):
        _probe(tmp_path, sample[:length])


def test_missing_file_returns_none(tmp_path):
    assert audio_probe.probe(str(tmp_path / "gone.flac")) is None


def test_summarize():
    cd = AudioFormat("FLAC", 16, 44100)
    aac = AudioFormat("AAC", None, 44100)
    assert audio_probe.summarize([cd, cd]) == "FLAC 16-bit / 44.1 kHz"
    assert audio_probe.summarize([aac, cd, cd]) == (
        "2x FLAC 16-bit / 44.1 kHz, 1x AAC 44.1 kHz")
    assert audio_probe.summarize([AudioFormat("MP3")]) == "MP3"
