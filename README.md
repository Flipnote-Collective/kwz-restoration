# kwz-restoration

<img src="media/kwz-kwz-audio.gif" width="320" alt="GIF of bart simpson lining up megaphones causing a sound blast, with KWZ audio related text added">

*(gif credit: https://github.com/J0w03L)*

Why some Flipnote Studio 3D .kwz files, mostly from the DSi Library, have distorted audio, and how to decode them
correctly.

TL;DR: in a KWZ audio track, ignore the first byte and decode the rest with initial step index 38, unless one of
three cheap checks shows the first byte is the real start. This is safe for notes made on a 3DS too, so there is no
need to know where a file came from.

## Background

KWZ audio is an IMA ADPCM variant: 12-bit predictor, step index 0 to 79, and codes that are 4 bits wide when the step
index is 18 or more and 2 bits wide below that. A track does not store the decoder's starting step index and predictor,
so the decoder has to assume them. Flipnote Studio 3D assumes step index 40 and predictor 0 for every track, and its own
encoder starts from the same state.

The DSi Library files were made in 2013 by Nintendo's bulk converter from Flipnote Hatena .ppm files. In those tracks
the first byte does not hold the two codes that the encoder's state after that byte implies. Decoding it with
initial step index 40 and initial predictor 0 (like the 3DS) leaves the decoder in the wrong state:

- Wrong predictor: a constant offset on the signal until a loud peak absorbs it. Usually inaudible.
- Wrong step index, when either half of the byte is an index-raising code: the decoder is 3 to 9 units too high and
disagrees with the encoder about which codes are 2-bit and which are 4-bit. On about 8% of tracks it never recovers and
[the whole track is mostly noise](https://twitter.com/AustinSudomemo/status/1220367326085832704).

## Why the first byte is wrong

Flipnote Studio 3D's audio encoder has a bug at the end of a track. KWZ codes never cross a byte, so a track usually
ends with a part-filled byte holding its last 1 to 3 codes. Instead of appending that byte, the encoder writes it,
shifted to the top bits, over the first byte of the track. Byte 0 is then the end of the audio, not its beginning.
A track that ends on a whole byte is untouched. This happens in every known version of the app.

It's assumed (but not confirmed) that the converter that Nintendo created used the same code as the app since this
behavior has been observed across 2,781 DSi Library tracks with a known original .ppm (1,733 BGM, 1,048 sound effects):

- Tracks that decode to the full expected length ended on a byte boundary, so nothing was left to misplace. Their first
byte is always `0x08` or `0x80`: two near-silent codes, a genuine start. That is 35% of tracks, the share the code
widths predict.
- Tracks that decode 1 to 3 samples short have a first byte that is exactly that many codes, at the widths the decoder's
state at the end of the track calls for, shifted to the top bits: 1,801 of 1,801. The same test on the second byte
passes about 60% of the time.
- Every track whose first byte throws the step index off is one of the short ones.
- Three sound effects come out 4 or 5 samples short and fit neither case. They are unexplained.

So the real first byte of a library track was most likely always `0x80` or `0x08`, which take a decoder from (40, 0) to
step index 38 with a predictor of +4 or -4. The first-byte rule starts from 38 and 0, since the byte that would tell the
two apart is gone. The noisy tracks are the ones whose last codes happened to be loud.

## Strategies

| Strategy | What it does | Result |
|----------|--------------|--------|
| Flipnote Studio 3D | Decode from step index 40, predictor 0. | What a console plays. In sync with the original on 92% of library BGM tracks. |
| Brute force (2020) | Decode from every step index 0 to 40, keep the quietest. | Finds *some* index the decoder converges from, often a low one that emits extra samples first, so the audio arrives late. A low index can also get stuck in 2-bit mode, which is quiet noise that "quietest" then picks. 41 decodes per track. |
| Brute force, refined | The same with a DC offset penalty and a fitted predictor, answers cached per track. | 95% in sync, but on the exact sample positions on only 37%. Up to 82 decodes per track. |
| Estimator | Keep 40 unless its decode is heavily clamped or much louder than the quietest of the 41. | 98.7% in sync, 96.9% on the exact sample positions. |
| ★ First-byte rule | Skip byte 0, decode from step index 38, predictor 0. | 100% in sync and on the exact sample positions (3,207 of 3,207 BGM tracks). One decode. Safe for notes made on a 3DS. |

Percentages are BGM tracks compared with their original .ppm, measured through a full KWZ to PPM conversion.

### The first-byte rule

For each track of any KWZ file:

1. Decide whether byte 0 is the real start of the track. It is when any of these holds:
   - Either of its low two bits is set (`byte0 & 3 != 0`).
   - It holds an index-raising code (`c & 7 >= 4` in either half) and so does byte 1.
   - It holds an index-raising code, the track decoded like the 3DS is exactly as long as a full track (981,854
   samples for the BGM, 32,728 for a sound effect), and decoded as in steps 3 and 4 it is not 1 to 3 samples short of
   that.
2. If it is, decode the whole track from step index 40 and predictor 0, like the 3DS. None of the three happens in a
DSi Library track.
3. Otherwise output two zero samples in place of byte 0,
4. and decode from byte 1 with step index 38 and predictor 0.

For a decoder that can only be given a start state, the equivalent is to decode from byte 0 with the state below and
zero the first two samples:

```
c1 = byte0 & 15            c2 = byte0 >> 4
adj = [-1, -1, -1, -1, 2, 4, 6, 8]      indexed by code & 7

step_index = 38 - adj[c1] - adj[c2]
predictor  = -(diff(c1, step_index) + diff(c2, step_index + adj[c1]))
```

where `diff` is the 4-bit ADPCM difference at that step index. This step index is 40 for 86% of library tracks and
37, 35, 33 or 31 for nearly all the rest: those are the tracks that "don't start at 40".

### Notes made on a 3DS

A KWZ does not say whether it came from the DSi Library. Bit 4 (`0x10`) of the KFH flags is set in every library file,
but it is a layer-depth setting in the app and is also set in 87% of notes made on a 3DS (346,826 of 398,858 sampled),
so it is no indicator. The rule does not need one, because it is right for 3DS notes as well:

- The app's own encoder has the misplaced last byte (above), so their byte 0 is usually not the start either.
- A microphone recording fades in from zero over 40 ms, so its real first byte is always `0x80`, the same state the
rule assumes. It also ends in silence, so the codes that land in byte 0 never move the step index, and for these tracks
the rule and the 3DS decode the rest of the track identically.
- Only imported sounds and sound effects mixed into the BGM can start loud or end mid-sound.

Step 1 of the rule is for the loud starts, where skipping byte 0 would garble the track:

- The misplaced codes are shifted to the top of the byte and always leave its low two bits clear, so a byte with either
set must be the real start. It is typically a sound effect that begins at full volume.
- A resampled import or a mix often starts with one near-silent sample and then the full sound, which gives a real
first byte that looks like misplaced codes (`0xc0` is common). The sound is then usually still moving in byte 1, which
it is not when the real start was near-silent.
- A track that fills its buffer and ended on a whole byte has nothing misplaced and decodes to exactly the full
length, which a decode on the wrong step index only does by accident.

The second and third checks only matter when byte 0 holds an index-raising code, since otherwise the rest of the track
decodes the same either way. When step 1 is wrong, the track is played as a 3DS plays it, so the rule with step 1 is
only worse than a 3DS where step 1 misses a real start.

Measured on 398,858 Flipnote Gallery World files (386,310 BGM and 122,418 sound effect tracks made on a 3DS), comparing
the rule with what a 3DS plays:

| | BGM | Sound effects |
|--|-----|---------------|
| Same decode after byte 0 | 98.87% | 97.63% |
| Differ for under 50 ms | 1.04% | 2.13% |
| Differ for 50 ms or more | 329 | 290 |
| ... the rule is right, the 3DS plays it wrong | 319 | 94 |
| ... the 3DS is right, and step 1 keeps its decode | 6 | 187 |
| ... the 3DS is wrong, but step 1 keeps its decode | 3 | 0 |
| ... the 3DS is right, the rule is wrong | 0 | 1 |
| ... undecided | 1 | 8 |

Which decode is right was settled mostly by length: a track that fills its buffer must decode to exactly the full
length, and only the right decode does. That decided 361 of the 416 tracks the 3DS plays wrong; the other 55 are tracks
where the 3DS decode is heavily clamped and the rule's is not. Of the 194 where the 3DS is right, 189 have a first byte
with a low bit set, 3 were decided by length and 2 by clamping (the weakest evidence, and the one track the rule gets
wrong is among them). Step 1 applied to 0 of 16,661 DSi Library tracks sampled.

With only the first check, the rule garbled 3 more BGM tracks, one of them for its whole length, and 1 more sound
effect. The byte 1 check costs
the 3 fixes in the table: tracks with a near-silent start followed at once by a jump to a constant offset, which
cannot be told from a loud start by their first bytes.

## Example Program

`kwz_restoration.py` is a short script holding the decoder and three of the strategies. It needs only Python 3, and for
a full production-ready KWZ parser see [flipnote.py](https://github.com/meemo/flipnote.py). The brute force search is
kept for reference and is slow in pure Python.

```shell
python kwz_restoration.py input.kwz [-o output.wav] [-t track] [-s strategy] [-r]
```

Without `-o` it prints, for each track, the start state its first byte implies:

```
Strategy: first-byte
BGM: 486827 bytes, first byte 0xf0 implies step index 31, predictor 226
```

Step index 40 with predictor 0 means a 3DS already plays the track correctly, another predictor means an offset, and
another step index means the 3DS is out of step with the encoder.

| `-s` | |
|------|--|
| `auto` (default) | `first-byte` |
| `first-byte` | The first-byte rule, including step 1 |
| `fs3d` | Step index 40, predictor 0 |
| `brute-force` | Quietest of step indices 0 to 40 |

`-r` adds the last 1 to 3 samples from byte 0 to a `first-byte` decode, when the byte reads only one way.

| `-t` | Track |
|------|-------|
| 0 (default) | BGM, background music |
| 1 to 4 | Sound effects 1 to 4 (DSi Library files never have a 4th) |

## Credits
- Everyone mentioned in [flipnote.js acknowledgments](https://flipnote.js.org/pages/docs/acknowledgements.html)
