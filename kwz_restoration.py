"""
Usage: python3 kwz_restoration.py input.kwz [-o output.wav] [-t track] [-s strategy] [-r]

See README.md for more information
"""

import argparse
import struct
import wave

SAMPLE_RATE = 16364
TRACKS = ("BGM", "SE1", "SE2", "SE3", "SE4")
# The most samples Flipnote Studio 3D records into a track: 60 seconds of BGM, 2 of a sound effect
CAPACITY = (981854, 32728, 32728, 32728, 32728)

# IMA ADPCM step table. KWZ only reaches entries 0 to 79.
# fmt: off
STEP_TABLE = (
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41,
    45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209,
    230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876,
    963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749,
    3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630,
    9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623,
    27086, 29794, 32767,
)
# fmt: on
INDEX_2BIT = (-1, 2, -1, 2)
INDEX_4BIT = (-1, -1, -1, -1, 2, 4, 6, 8) * 2


def diff_4bit(code, step):
    diff = step >> 3
    if code & 1:
        diff += step >> 2
    if code & 2:
        diff += step >> 1
    if code & 4:
        diff += step
    return -diff if code & 8 else diff


def diff_2bit(code, step):
    diff = (step >> 3) + (step if code & 1 else 0)
    return -diff if code & 2 else diff


def decode_state(data, step_index, predictor, bits=8):
    """KWZ ADPCM: a code is 4 bits wide when the step index is 18 or more and
    half of the byte is still unread, else 2 bits. Codes are read from bit 0 up.

    Returns (samples, step index, predictor). `bits` is how much of each byte to
    read; None is returned if the codes do not end exactly there."""
    out = []
    for byte in data:
        bit_pos = 0
        while bit_pos < bits:
            step = STEP_TABLE[step_index]
            if step_index < 18 or bit_pos > 4:
                if bit_pos + 2 > bits:
                    return None
                code = (byte >> bit_pos) & 0x3
                predictor += diff_2bit(code, step)
                step_index += INDEX_2BIT[code]
                bit_pos += 2
            else:
                if bit_pos + 4 > bits:
                    return None
                code = (byte >> bit_pos) & 0xF
                predictor += diff_4bit(code, step)
                step_index += INDEX_4BIT[code]
                bit_pos += 4
            step_index = max(0, min(79, step_index))
            predictor = max(-2048, min(2047, predictor))
            out.append(predictor * 16)
    return out, step_index, predictor


def decode(data, step_index, predictor):
    return decode_state(data, step_index, predictor)[0]


# ---- Strategies: each takes a track's raw bytes and returns a list of 16-bit samples ----


def fs3d(data):
    """What Flipnote Studio 3D does for every track: step index 40, predictor 0.
    What a console plays. Wrong whenever byte 0 is a misplaced tail that moves
    the step index."""
    return decode(data, 40, 0)


def first_byte(data, capacity=None, restore_tail=False):
    """The fix, safe for every KWZ: byte 0 does not belong to the start of the
    stream. Replace its two samples with silence and decode the rest from the
    state a fresh encoder is in after two near-silent samples.

    Byte 0 holds the track's last 1 to 3 codes instead, moved to its top bits.
    restore_tail decodes them at the end when the byte can be read only one way.

    Byte 0 is decoded as-is, like the 3DS, when is_real_start says it is the
    real start. capacity is the track's entry in CAPACITY."""
    if len(data) < 2 or is_real_start(data, capacity):
        return fs3d(data)
    pcm, step_index, predictor = decode_state(data[1:], 38, 0)
    if restore_tail and data[0] not in (
        0x08,
        0x80,
    ):  # those two are a real, near-silent start
        reads = [
            decode_state([data[0] >> (8 - bits)], step_index, predictor, bits)
            for bits in (2, 4, 6)
            if data[0] & (0xFF >> bits) == 0
        ]
        reads = [r for r in reads if r]
        if len(reads) == 1:
            pcm += reads[0][0]
    return [0, 0] + pcm


def raises_index(byte):
    """True when either half of the byte, read as a 4-bit code, raises the step index."""
    return byte & 7 >= 4 or (byte >> 4) & 7 >= 4


def is_real_start(data, capacity=None):
    """True when byte 0 is the real start of the track and not misplaced tail
    codes, so that the track should be decoded like the 3DS does.

    1. Misplaced codes are shifted to the top of the byte and always leave its
       low two bits clear, so a byte with either set is a real (loud) start.
    2. A byte 0 with no index-raising code leaves the rest of the track the
       same either way, so it is treated as misplaced.
    3. An index-raising code in byte 1 means the sound was already loud by its
       third sample, which a track with a near-silent real start never is.
    4. A track that fills its buffer and ended on a whole byte has nothing
       misplaced and decodes to exactly the capacity. If the 3DS decode has that
       length and the first-byte decode cannot (it would be 1 to 3 short),
       byte 0 is real."""
    if data[0] & 3:
        return True
    if not raises_index(data[0]):
        return False
    if raises_index(data[1]):
        return True
    if capacity is None:
        return False
    skipped = len(decode(data[1:], 38, 0)) + 2
    return len(fs3d(data)) == capacity and not 1 <= capacity - skipped <= 3


def brute_force(data):
    """Historical (2020): try step indices 0 to 40 and keep the quietest decode.
    Slow, and it settles for any index the decoder converges from, which is
    often a low one that delays the audio or is not the audio at all."""
    return min(
        (decode(data, i, 0) for i in range(41)),
        key=lambda pcm: sum(s * s for s in pcm) / len(pcm),
    )


STRATEGIES = {"first-byte": first_byte, "fs3d": fs3d, "brute-force": brute_force}


def implied_start(byte0):
    """The start state from which decoding byte 0 lands where the first-byte
    rule starts. (40, 0) means the 3DS already plays the track correctly; another
    predictor is a constant offset; another step index puts the 3DS out of step."""
    c1, c2 = byte0 & 0xF, byte0 >> 4
    step_index = 38 - INDEX_4BIT[c1] - INDEX_4BIT[c2]
    predictor = -(
        diff_4bit(c1, STEP_TABLE[step_index])
        + diff_4bit(c2, STEP_TABLE[step_index + INDEX_4BIT[c1]])
    )
    return step_index, predictor


def read_kwz(path):
    """Return (KFH flags, [raw bytes of the five audio tracks]).

    Flag bit 4 (0x10) is set in every DSi Library file, but also in most notes
    made on a 3DS, so nothing here uses it."""
    with open(path, "rb") as f:
        data = f.read()
    size = len(data) - 256  # the file ends with a 256-byte signature

    sections = {}
    offset = 0
    while offset + 8 <= size:
        magic = data[offset : offset + 3]
        section_size = struct.unpack_from("<I", data, offset + 4)[0]
        if magic == b"KTN":
            section_size = (
                section_size + 3
            ) & ~3  # padded to a multiple of 4 in some files
        sections[magic] = offset
        offset += section_size + 8
    if b"KFH" not in sections or b"KSN" not in sections:
        raise SystemExit(f"{path}: not a KWZ file with a header and sound section")

    # KFH: 8 section header, 4 CRC32, 3 timestamps/version, 3 author IDs (10 each),
    # 3 author names (22 each), 3 filenames (28 each), frame count, thumbnail index, flags
    flags = struct.unpack_from("<H", data, sections[b"KFH"] + 208)[0]

    # KSN: 8 section header, 4 speed, 5 track sizes, 4 CRC32, then the tracks back to back
    sizes = struct.unpack_from("<5I", data, sections[b"KSN"] + 12)
    tracks = []
    offset = sections[b"KSN"] + 36
    for track_size in sizes:
        tracks.append(data[offset : offset + track_size])
        offset += track_size
    return flags, tracks


def main():
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("kwz", help="input .kwz file")
    ap.add_argument(
        "-s",
        "--strategy",
        choices=("auto", *STRATEGIES),
        default="auto",
        help="auto (default) is first-byte, which is safe for every KWZ",
    )
    ap.add_argument(
        "-t",
        "--track",
        type=int,
        choices=range(5),
        default=0,
        help="track to write with -o: 0=BGM (default), 1-4=SE1-SE4",
    )
    ap.add_argument(
        "-r",
        "--restore-tail",
        action="store_true",
        help="first-byte only: also decode the track's last 1 to 3 samples "
        "from byte 0 when it can be read only one way",
    )
    ap.add_argument(
        "-o", "--output", metavar="WAV", help="write the decoded track here"
    )
    args = ap.parse_args()

    _, tracks = read_kwz(args.kwz)

    strategy = args.strategy
    if strategy == "auto":
        strategy = "first-byte"
    print(f"Strategy: {strategy}")

    for name, data in zip(TRACKS, tracks):
        if not data:
            continue
        if len(data) >= 2 and is_real_start(data, CAPACITY[TRACKS.index(name)]):
            print(
                f"{name}: {len(data)} bytes, first byte 0x{data[0]:02x} "
                f"is a real start, decoded as-is from step index 40"
            )
            continue
        step_index, predictor = implied_start(data[0])
        print(
            f"{name}: {len(data)} bytes, first byte 0x{data[0]:02x} "
            f"implies step index {step_index}, predictor {predictor}"
        )

    if args.output:
        if not tracks[args.track]:
            raise SystemExit(f"{TRACKS[args.track]} is empty")
        if strategy == "first-byte":
            pcm = first_byte(
                tracks[args.track], CAPACITY[args.track], args.restore_tail
            )
        else:
            pcm = STRATEGIES[strategy](tracks[args.track])
        with wave.open(args.output, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(SAMPLE_RATE)
            wav.writeframes(struct.pack(f"<{len(pcm)}h", *pcm))
        print(f"Wrote {TRACKS[args.track]} ({len(pcm)} samples) to {args.output}")


if __name__ == "__main__":
    main()
