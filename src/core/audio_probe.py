"""Read the real audio format from a downloaded file's headers.

The requested quality, the file extension and streamrip's folder name only say
what was asked for. TIDAL can answer a hi-res request with AAC, so Auryn reads
the container headers to report what actually arrived.

Standard library only: streamrip (and its mutagen) usually lives in a separate
pipx environment that Auryn cannot import from.
"""

import os
import struct
from collections import Counter
from typing import NamedTuple, Optional

LOSSLESS_CODECS = frozenset({"FLAC", "ALAC"})

# MP4 sample-entry types -> codec name.
_MP4_CODECS = {
    b"mp4a": "AAC",
    b"fLaC": "FLAC",
    b"alac": "ALAC",
    b"ec-3": "E-AC-3",
    b"ac-3": "AC-3",
    b"ac-4": "AC-4",
}

# Where a track's codec description lives, outermost box first.
_STSD_PATH = (b"moov", b"trak", b"mdia", b"minf", b"stbl", b"stsd")

_AUDIO_ENTRY_SIZE = 36  # box header + AudioSampleEntry fields
_MAX_STSD_SIZE = 1 << 20


class AudioFormat(NamedTuple):
    codec: str
    bit_depth: Optional[int] = None  # None for lossy codecs
    sample_rate: Optional[int] = None  # Hz

    @property
    def lossless(self):
        return self.codec in LOSSLESS_CODECS

    def __str__(self):
        details = []
        if self.bit_depth:
            details.append(f"{self.bit_depth}-bit")
        if self.sample_rate:
            details.append(f"{self.sample_rate / 1000:g} kHz")
        return " ".join([self.codec, " / ".join(details)]).strip()


def probe(path):
    """Return the :class:`AudioFormat` of *path*, or None if unrecognised."""
    try:
        with open(path, "rb") as fh:
            _skip_id3(fh)
            start = fh.tell()
            head = fh.read(12)
            if head[:4] == b"fLaC":
                fh.seek(start + 4)
                return _parse_streaminfo(fh.read(38))
            if head[4:8] == b"ftyp":
                return _probe_mp4(fh, start, os.fstat(fh.fileno()).st_size)
            if _is_mp3_frame(head):
                return AudioFormat("MP3")
    except (OSError, struct.error):
        pass
    return None


def summarize(formats):
    """Describe *formats* in one line, e.g. ``9x FLAC 16-bit / 44.1 kHz, 1x AAC``."""
    counts = Counter(str(f) for f in formats)
    if len(counts) == 1:
        return next(iter(counts))
    return ", ".join(f"{n}x {label}" for label, n in counts.most_common())


def _skip_id3(fh):
    """Move past a leading ID3v2 tag, if there is one."""
    head = fh.read(10)
    size = 0
    if len(head) == 10 and head[:3] == b"ID3":
        for byte in head[6:10]:
            size = (size << 7) | (byte & 0x7F)
        size += 10
    fh.seek(size)


def _is_mp3_frame(head):
    # Frame sync plus a non-zero layer; layer 0 is an AAC (ADTS) stream.
    return (len(head) >= 2 and head[0] == 0xFF
            and head[1] & 0xE0 == 0xE0 and head[1] & 0x06 != 0)


def _parse_streaminfo(block):
    """Parse a FLAC metadata block that must be STREAMINFO (type 0)."""
    if len(block) < 38 or block[0] & 0x7F != 0:
        return None
    # 20 bits sample rate, 3 bits channels - 1, 5 bits bit depth - 1.
    packed = int.from_bytes(block[14:18], "big")
    sample_rate = packed >> 12
    if not sample_rate:
        return None
    return AudioFormat("FLAC", ((packed >> 4) & 0x1F) + 1, sample_rate)


def _boxes(fh, start, end):
    """Yield ``(type, payload_start, box_end)`` for each MP4 box in a range."""
    while start + 8 <= end:
        fh.seek(start)
        size, kind = struct.unpack(">I4s", fh.read(8))
        header = 8
        if size == 1:
            size = struct.unpack(">Q", fh.read(8))[0]
            header = 16
        elif size == 0:
            size = end - start
        if size < header or start + size > end:
            return  # truncated or corrupt
        yield kind, start + header, start + size
        start += size


def _probe_mp4(fh, start, end, path=_STSD_PATH):
    """Follow *path* through the box tree to the first audio track's format."""
    for kind, payload, box_end in _boxes(fh, start, end):
        if kind != path[0]:
            continue
        if len(path) > 1:
            found = _probe_mp4(fh, payload, box_end, path[1:])
        else:
            fh.seek(payload)
            found = _parse_stsd(fh.read(min(box_end - payload, _MAX_STSD_SIZE)))
        if found:
            return found
    return None


def _parse_stsd(stsd):
    """Return the format of the first sample entry, if it is audio."""
    entry = stsd[8:]  # version/flags + entry count
    if len(entry) < _AUDIO_ENTRY_SIZE:
        return None
    codec = _MP4_CODECS.get(entry[4:8])
    if codec is None:
        return None
    # The entry's own rate field is 16-bit, too small for hi-res, so lossless
    # codecs are read from their dedicated config box.
    config = entry[_AUDIO_ENTRY_SIZE:]
    if codec == "FLAC":
        return _parse_streaminfo(config[12:50]) if config[4:8] == b"dfLa" else None
    if codec == "ALAC":
        if config[4:8] != b"alac" or len(config) < 36:
            return None
        return AudioFormat("ALAC", config[17], int.from_bytes(config[32:36], "big"))
    return AudioFormat(codec, None, struct.unpack(">H", entry[32:34])[0] or None)
