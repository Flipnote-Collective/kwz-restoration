# kwz-restoration

<img src="media/kwz-kwz-audio.gif" width="320" alt="GIF of bart simpson lining up megaphones causing a sound blast, with KWZ audio related text added">

*(GIF credit: https://github.com/J0w03L)*

Reference guide and decoder tool explaining why Flipnote Studio 3D `.kwz` files (especially from the 2013 DSi Library) produce distorted audio, and how to decode every track cleanly in a single pass.

## Quick Fix (First-Byte Rule)

For any KWZ audio track (DSi Library or native Flipnote Studio 3D):

1. Check whether byte `0` is a genuine start of audio (true if any of the following holds):
   - Either of its low two bits is set (`byte0 & 0x03 != 0`).
   - Both byte `0` and byte `1` contain an index-raising 4-bit code (`(code & 7) >= 4` in either nibble).
   - Byte `0` contains an index-raising code, decoding the full track from `(step_index=40, predictor=0)` produces exact track capacity (`981,854` samples for BGM, `32,728` for a sound effect), and decoding via steps 3-4 is not 1-3 samples short of that capacity.
2. If any check passes, decode the entire track from `step_index = 40` and `predictor = 0` (matching Flipnote Studio 3D).
3. Otherwise, output two zero samples (`[0, 0]`) in place of byte `0`.
4. Decode the remaining bytes (`data[1:]`) from `step_index = 38` and `predictor = 0`.

This rule requires one decode per track, needs no provenance detection between DSi Library and native 3DS files, and achieves 100% exact sample alignment on verified DSi Library BGM tracks (3,207 of 3,207).

### Fixed-Entry Decoder Equivalent

If your decoder can only accept a starting `(step_index, predictor)` and cannot skip byte `0`, decode from byte `0` with the state below and zero out the first two output samples:

```python
c1 = byte0 & 0x0F
c2 = byte0 >> 4
adj = (-1, -1, -1, -1, 2, 4, 6, 8)  # indexed by code & 7

step_index = 38 - adj[c1 & 7] - adj[c2 & 7]
predictor  = -(diff_4bit(c1, step_index) + diff_4bit(c2, step_index + adj[c1 & 7]))
```

Here `diff_4bit` is the signed 4-bit IMA ADPCM sample delta at that step index. This formula yields step index `40` for 86% of DSi Library tracks and `37`, `35`, `33`, or `31` for nearly all remaining tracks.

## Why KWZ Audio Distorts

### Codec Basics

KWZ audio uses a variable-width IMA ADPCM codec: a 12-bit predictor, step indices `0`-`79`, and codes that are 4 bits wide when `step_index >= 18` (with at least 4 bits left in the byte) and 2 bits wide below `18`. Tracks store no starting state header. Both the encoder and decoder in Flipnote Studio 3D start every track at `step_index = 40` and `predictor = 0`.

### The Encoder Tail-Byte Bug

Flipnote Studio 3D's audio encoder has a write-index bug at the end of a track, present in every known version of the app. Because KWZ codes never cross a byte boundary, a track ending mid-byte leaves its final 1-3 codes in a partially filled byte. Instead of appending that byte to the end of the track, the encoder shifts its codes to the top bits and overwrites byte `0`. Tracks that happen to end on a whole byte are left intact.

When byte `0` holds the end of the track instead of the beginning, decoding it from `(40, 0)` puts the decoder into the wrong state entering byte `1`:

- **Wrong predictor:** Adds a constant DC offset until a loud peak clamps and absorbs it. Usually inaudible.
- **Wrong step index:** Whenever either nibble of byte `0` is an index-raising code (`(code & 7) >= 4`), the decoder enters byte `1` 3-9 step-index units too high and loses agreement with the encoder on 2-bit vs. 4-bit code widths. On roughly 8% of DSi Library tracks, the decoder never recovers and [the whole track turns into noise](https://twitter.com/AustinSudomemo/status/1220367326085832704).

### Empirical Proof on DSi Library Tracks

Nintendo's 2013 bulk converter created the DSi Library by transcoding Flipnote Hatena `.ppm` files into `.kwz`. Comparing 2,781 DSi Library tracks against their known original `.ppm` recordings (1,733 BGM and 1,048 sound effects) shows that the converter shared the exact same tail-byte overwrite behavior:

- **Full-length tracks (35% of tracks):** Ended on a byte boundary, leaving nothing to overwrite byte `0`. Their first byte is always `0x08` or `0x80` (two near-silent 4-bit codes that move `(40, 0)` to `step_index = 38` and `predictor = +4` or `-4`). The 35% share matches theoretical code-width probabilities.
- **Short tracks (1-3 samples short):** Byte `0` matches exactly those 1-3 missing tail codes, at the widths required by the end-of-track decoder state and shifted into the top bits, in 1,801 of 1,801 tracks. Running the same test on byte `1` passes only ~60% of the time.
- **All noisy tracks are short tracks:** Every track whose byte `0` disrupts the step index belongs to the short group. (Three sound effects decode 4-5 samples short and fit neither case; they remain unexplained.)

Because the genuine first byte of a DSi Library track was always `0x08` or `0x80`, the encoder always entered byte `1` at `step_index = 38` and `predictor = +/-4`. The First-Byte Rule starts at `(38, 0)` because the overwritten byte `0` is lost. Distorted DSi Library tracks are simply those whose final 1-3 codes happened to be loud.

## Decoding Strategy Comparison

Percentages measure DSi Library BGM tracks compared against their original `.ppm` audio through a full KWZ-to-PPM conversion:

| Strategy | Method | Decodes per track | Result |
| --- | --- | --- | --- |
| Flipnote Studio 3D | Decode from `(40, 0)`. | 1 | Matches retail console playback. In sync on 92% of library BGM tracks; ~8% degrade into noise. |
| Brute force (2020) | Decode from every step index `0`-`40`; keep lowest RMS energy. | 41 | Often selects a low index that emits extra samples before converging (delayed audio) or gets stuck in 2-bit mode, producing quiet noise that fools the lowest-energy test. |
| Brute force, refined | Same sweep with a DC-offset penalty and fitted predictor; cached per track. | Up to 82 | 95% in sync, but exact sample positions on only 37%. |
| Estimator | Keep `40` unless heavily clamped or much louder than the quietest of `0`-`40`. | 1-41 | 98.7% in sync, 96.9% exact sample positions. |
| First-byte rule (recommended) | Skip byte `0`; decode from `(38, 0)` unless step 1 detects a real start. | 1 | 100% in sync and 100% exact sample positions (3,207 of 3,207 BGM tracks). Safe for native 3DS notes. |

## Safety on Native Flipnote Studio 3D Files

A `.kwz` file contains no flag stating whether it came from the DSi Library. Bit 4 (`0x10`) of the `KFH` flags is set in every DSi Library file, but it controls layer-depth behavior in Flipnote Studio 3D and is also set in 87% of native 3DS notes (346,826 of 398,858 sampled).

The First-Byte Rule does not need provenance detection because it works on native 3DS notes as well:

- Flipnote Studio 3D's own encoder contains the same tail-byte overwrite bug, so byte `0` is usually misplaced on native tracks too.
- Microphone recordings fade in from zero over 40 ms (so their real byte `0` is `0x80`, landing on `(38, -4)`) and end in silence (so the overwritten tail codes do not raise the step index). For microphone recordings, the rule and retail 3DS playback decode byte `1` onward identically.
- Only imported audio and sound effects mixed into BGM can start loud or end mid-sound.

Step 1 protects loud starts where skipping byte `0` would corrupt playback:

1. **Low two bits set (`byte0 & 0x03 != 0`):** Misplaced tail codes are shifted up by 2, 4, or 6 bits, leaving bits `0`-`1` clear. Any set bit in `0`-`1` proves byte `0` is a real start (typically a sound effect beginning at full volume).
2. **Byte `1` also raises step index:** Resampled imports and mixes often start with one near-silent sample followed immediately by full volume, producing a real byte `0` that looks like shifted tail codes (`0xC0` is common). In those tracks, byte `1` also raises the step index, which does not happen after a near-silent start.
3. **Exact full-capacity match:** A track that fills its recording buffer and ends on a whole byte has no misplaced tail and decodes from `(40, 0)` to exact capacity (`981,854` BGM or `32,728` SFX samples). A decode on the wrong step index rarely hits that length by chance.

Checks 2 and 3 only apply when byte `0` holds an index-raising code, because otherwise byte `1` onward decodes identically either way. When step 1 triggers incorrectly, playback simply falls back to retail 3DS behavior.

### Validation on 398,858 Flipnote Gallery World Files

Comparing the First-Byte Rule against retail Flipnote Studio 3D decoding across 398,858 native 3DS files (386,310 BGM tracks and 122,418 sound effects):

| Outcome vs. retail Flipnote Studio 3D | BGM | Sound effects |
| --- | --- | --- |
| Identical decode after byte `0` | 98.87% | 97.63% |
| Differ for under 50 ms | 1.04% | 2.13% |
| Differ for 50 ms or more (total) | 329 | 290 |
| First-byte rule right, 3DS plays wrong | 319 | 94 |
| 3DS right, step 1 keeps 3DS decode | 6 | 187 |
| 3DS wrong, step 1 keeps 3DS decode | 3 | 0 |
| 3DS right, first-byte rule wrong | 0 | 1 |
| Undecided | 1 | 8 |

Ground truth was decided mainly by full-buffer length (361 of the 416 tracks the 3DS plays wrong) and by severe clamping vs. clean decode (the remaining 55). Of the 194 tracks where the 3DS is right, 189 have a low bit set in byte `0`, 3 were decided by length, and 2 by clamping (the weakest signal, which includes the single sound effect the rule gets wrong). Step 1 triggered on 0 of 16,661 sampled DSi Library tracks.

Without checks 2 and 3 (using only check 1), the rule garbled 3 additional BGM tracks (one for its entire duration) and 1 additional sound effect. Check 2 trades away the 3 fixes shown in the table: tracks with a near-silent start followed immediately by a jump to a constant offset, which cannot be separated from a loud start by their first two bytes alone.

## Example Program (`kwz_restoration.py`)

`kwz_restoration.py` is a standalone Python 3 reference script implementing the KWZ ADPCM decoder and three decoding strategies. For a full production KWZ parser, see [flipnote.py](https://github.com/meemo/flipnote.py). The `brute-force` mode is included for historical comparison and is slow in pure Python.

```shell
python kwz_restoration.py input.kwz [-o output.wav] [-t track] [-s strategy] [-r]
```

Without `-o`, the script inspects every non-empty track and prints the starting state implied by its first byte:

```text
Strategy: first-byte
BGM: 486827 bytes, first byte 0xf0 implies step index 31, predictor 226
```

Step index `40` with predictor `0` means a 3DS already plays the track cleanly. A different predictor means a DC offset, and a different step index means retail 3DS playback loses synchronization with the encoder.

### Options

| Option | Values | Description |
| --- | --- | --- |
| `-s`, `--strategy` | `auto` (default), `first-byte`, `fs3d`, `brute-force` | `auto` runs `first-byte` (including step 1). `fs3d` decodes from `(40, 0)`. `brute-force` picks the quietest RMS decode over step indices `0`-`40`. |
| `-t`, `--track` | `0` (default), `1`-`4` | Track to export with `-o`: `0` = BGM, `1`-`4` = SE1-SE4 (DSi Library files never contain SE4). |
| `-r`, `--restore-tail` | flag | `first-byte` only: also appends the final 1-3 samples recovered from byte `0` when byte `0` parses unambiguously at only one bit width. |
| `-o`, `--output` | path | Write decoded 16-bit mono 16,364 Hz PCM audio to a WAV file. |

## Credits

- Everyone mentioned in [flipnote.js acknowledgments](https://flipnote.js.org/pages/docs/acknowledgements.html)
