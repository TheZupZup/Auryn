"""Minimal audio headers, byte for byte what the format probe reads."""

import struct


def _box(kind, payload):
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def _streaminfo(bits, rate):
    packed = (rate << 12) | (1 << 9) | ((bits - 1) << 4)  # stereo
    body = bytes(10) + packed.to_bytes(4, "big") + bytes(20)
    return b"\x80" + len(body).to_bytes(3, "big") + body


def flac(bits=16, rate=44100):
    return b"fLaC" + _streaminfo(bits, rate)


def _mp4(entry_type, rate_field, config=b"", *, mdat_first=False):
    fields = (bytes(6) + struct.pack(">H", 1) + bytes(8)
              + struct.pack(">HHI", 2, 16, 0)
              + struct.pack(">I", (rate_field & 0xFFFF) << 16))
    stsd = _box(b"stsd", bytes(4) + struct.pack(">I", 1)
                + _box(entry_type, fields + config))
    moov = stsd
    for kind in (b"stbl", b"minf", b"mdia", b"trak", b"moov"):
        moov = _box(kind, moov)
    mdat = _box(b"mdat", bytes(64))
    ftyp = _box(b"ftyp", b"M4A " + bytes(4))
    return ftyp + (mdat + moov if mdat_first else moov + mdat)


def aac(rate=44100, **kwargs):
    return _mp4(b"mp4a", rate, _box(b"esds", bytes(20)), **kwargs)


def flac_in_mp4(bits=24, rate=96000):
    return _mp4(b"fLaC", 0, _box(b"dfLa", bytes(4) + _streaminfo(bits, rate)))


def alac(bits=24, rate=96000):
    config = (bytes(5) + bytes([bits]) + bytes(14) + struct.pack(">I", rate))
    return _mp4(b"alac", 0, _box(b"alac", bytes(4) + config))
