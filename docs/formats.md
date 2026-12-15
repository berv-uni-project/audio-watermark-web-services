# Audio formats and re-encoding

The Embedder and Extractor work on PCM sample arrays only. A format is a pluggable
Audio_Format_Handler that decodes a container to PCM and encodes PCM back
(`backend/watermark_core/formats.py`). This page states, for each format, whether the output is
re-encoded and what quality loss that causes (Requirement 9.10). To add a format, follow the
[developer guide](developer-guide.md#add-an-audio-format).

The list of formats that the running service accepts is `GET /formats` ([OpenAPI](openapi.yaml)). A
file whose content matches no handler is rejected with HTTP 415 and the list of supported formats.
Detection reads the file's leading bytes, never the file name or extension.

## Supported today

| Format | Handler | Lossy | Input | Output |
|---|---|---|---|---|
| WAV (RIFF/WAVE) | `WavHandler` | No | 8, 16, 24, 32-bit integer PCM and 32-bit float, any channel count and sample rate | The same sample format, sample rate, and channel count as the input |

WAV is the only handler that ships. The Platform does not read MP3, AAC, M4A, FLAC, OGG, or any other
container yet. See "Not supported" below.

### WAV: what re-encoding does

The output is **always re-encoded**: the watermarked samples are written to a new file. Because the
container is lossless, the re-encoding adds no codec loss. It has these effects:

| Effect | Detail |
|---|---|
| Bit depth, sample rate, channel count | Preserved. The Embedder keeps them, and the handler writes the sample type of the input (`PCM_8`, `PCM_16`, `PCM_24`, `PCM_32`, or `FLOAT`). |
| Rounding | Samples are processed as 64-bit floats in [-1, 1] and rounded to the nearest integer step of the original bit depth, with clipping at full scale. This adds quantisation noise of half a step at most. It is negligible at 16 bits and above, and audible as hiss at 8 bits. |
| Watermark amplitude | The watermark is a small signal added to the host. At the default profile the SNR is at least 30 dB. At 8 bits, the quantisation noise of the format is itself near that level, so an 8-bit file keeps less margin. The result of the 8-bit requantisation attack is in [robustness](robustness.md). |
| Float output | Stored as 32-bit float. A 64-bit float source (not accepted) would not round-trip. |
| Metadata | **Not preserved.** The handler writes only the `fmt ` and `data` chunks. Other RIFF chunks in the input (for example `LIST` tags or cue points) are dropped. |
| Header form | The plain PCM header is used for mono and stereo up to 16 bits. The extensible header (`WAVE_FORMAT_EXTENSIBLE`) is used for more than two channels or more than 16 bits. |
| Truncated input | A data chunk that declares more bytes than the file holds is read up to the end of the file. |
| Size | A file whose result would exceed the 4 GiB RIFF limit is rejected with `unsupported_format`. The API limit of 100 MB is far below it. |

If you need the original container and tags, keep the original file. The Platform returns a new WAV.

## Not supported (and what to expect when added)

| Format | State | Notes for a future handler |
|---|---|---|
| MP3 | No handler. HTTP 415. | Lossy. The output would be re-encoded by the codec, which adds its own quality loss and changes the samples, so the watermark must survive the encoding that the Platform itself performs. The benchmark applies MP3 at 128 kbps as an attack to the watermarked audio ([robustness](robustness.md)). That result is the best available evidence, but it is not a test of a handler. The handler must set `lossy = True`. |
| AAC, M4A | No handler. HTTP 415. | Lossy, same considerations as MP3. The benchmark includes AAC at 128 kbps as an attack, without a pass threshold. |
| FLAC | No handler. HTTP 415. | Lossless. Re-encoding would be exact for the same bit depth. |
| OGG, Opus, others | No handler. HTTP 415. | Lossy. As MP3. |

### The lossy flag

A handler declares `lossy = True`, and `GET /formats` shows it. The profile table has a
`lossy_tolerant` field (true for `robust`), and Requirement 9.8 says that the Embedder applies a
lossy-tolerant strength preset for a lossy format. **No code applies this preset yet**, because no lossy
handler exists to trigger it. When the first lossy handler is added, wire the selection (the choice of
a lossy-tolerant profile or strength for that format) and measure the result with the Robustness_Suite
before you call the format supported.

## Quality loss of the watermark itself

Independent of the format, the watermark is added noise. At the default profile the SNR between the
original and the watermarked audio is at least 30 dB, which is a conservative engineering bound and not
a statement that the watermark is inaudible to everyone on every recording. The `light` and `robust`
profiles are not clamped, and their SNR is not measured here. If audibility matters for your content,
listen to the result for the chosen profile before you publish.
