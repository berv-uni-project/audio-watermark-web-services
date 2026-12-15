# Developer guide

For people who change `backend/watermark_core`. Setup, test commands, and lint rules are in the
[README](../README.md#tests) and [CONTRIBUTING](../CONTRIBUTING.md). How the algorithm works is in
[algorithm](algorithm.md).

## Ground rules for the core library

- `watermark_core` imports only NumPy, SciPy, `reedsolo`, and the standard library. It must not import
  FastAPI, Pydantic, SQLAlchemy, Celery, or boto3. A test fails when it does
  (`backend/tests/test_core_structure.py`).
- The Embedder and Extractor see only an `AudioBuffer`: a `(channels, frames)` float64 array in
  [-1, 1], a sample rate, and the `SourceParams` of the file. They know nothing about containers.
- Failure is a typed exception from `errors.py` with a stable `code`. Never return an error string in
  place of a result.
- The API and Worker contain no watermark logic. They call the registries.

## Try the library without a service

```python
from watermark_core import (
    ExtractStatus, Payload, default_algorithm_registry, default_registry, derive, encode, get_profile,
)

formats = default_registry()
algorithms = default_algorithm_registry()
# At the built-in strength (0.02) extraction currently returns not_found, see docs/robustness.md.
profile = get_profile("standard").with_strength(0.3)
keys = derive("a long test key, not a real one")      # never use a customer's key here

with open("input.wav", "rb") as handle:
    handler, audio = formats.decode(handle.read())

bits = encode(Payload.text("owner: example"), keys, profile.ecc_rate)
marked = algorithms.get_embedder().embed(audio, bits, keys, profile)
with open("marked.wav", "wb") as handle:
    handle.write(handler.encode(marked))

result = algorithms.get_extractor().extract(marked, keys, None, profile)
assert result.status is ExtractStatus.VERIFIED
print(result.payload, result.ber_estimate, result.corrected_symbols)
```

The file must be long enough: use `watermark_core.check(duration_s, description, profile, sample_rate)`
or the table in [capacity](capacity.md).

## Add an audio format

Requirement: the new format must work **without any change** to the Embedder, Extractor, Job model, or
API routes. A test registers a dummy handler to prove this and you add one for yours.

1. **Write the handler** in `backend/watermark_core/formats.py` (or a new module in the package that
   uses only allowed imports). Subclass `AudioFormatHandler`:

   | Member | Contract |
   |---|---|
   | `name` | Unique short name, for example `"flac"`. Registering a duplicate name raises `ValueError`. |
   | `extensions`, `mime_types` | Tuples. The API uses them to pick a handler for an upload, together with content detection. The first extension is used for result files. |
   | `lossy` | `True` for a lossy codec. `GET /formats` reports it. |
   | `head_size` | How many leading bytes `detect` needs. |
   | `detect(head)` | Return `True` from the magic bytes. Never look at a file name. |
   | `decode(data)` | Return an `AudioBuffer`. Put what `encode` needs in `SourceParams` (`bit_depth`, `subtype`, `lossy`). Raise `DecodeFailed` for a damaged file and `UnsupportedFormat` for a valid file in an unsupported variant. |
   | `encode(buffer)` | Return the file bytes, using `buffer.source`. Keep the sample rate, channel count, and bit depth where the format allows. |

   Do not trust sizes from the file. Bound every allocation, as `WavHandler` does, because the input is
   uploaded by users.
2. **Register it** in `default_registry()` at the end of `formats.py`. The API and the Worker both call
   `default_registry()`, so this is the only wiring.
3. **Add tests** in `backend/tests/`:
   - detection by content, and rejection of other content and of the wrong extension with the right content;
   - decode then encode keeps sample rate, channels, and bit depth, and the samples within the format's
     tolerance (exact for lossless formats);
   - a hostile file (truncated, wrong sizes) raises a typed error and does not allocate without bound;
   - embed then extract through the handler returns `ExtractStatus.VERIFIED`, as
     `test_embedder_and_extractor_work_unchanged_on_dummy_pcm` does for the dummy handler in
     `tests/test_core_structure.py`.
4. **If the format is lossy**, measure it. Run the Robustness_Suite for the profile that you want to
   support, with the codec as an attack (it already includes MP3 and AAC at 128 kbps), and record the
   result in [robustness](robustness.md). Then connect the `lossy_tolerant` profile field to the format:
   today no code reads it (see [formats](formats.md)). Do not mark the format supported without a
   measurement.
5. **Document it** in [formats](formats.md): whether the output is re-encoded, what quality loss the
   re-encoding causes, and what is not preserved (tags, chapters, cover art).
6. **Check** `GET /formats` lists it and that an upload of a file in that format reaches `finished`.
   Update `docs/openapi.yaml` with `make schema` only if the API schema changed. It should not.

New system dependencies (for example `ffmpeg` or `libsndfile`) must be added to the Dockerfiles in
`backend/`, pinned, and mentioned in the README prerequisites. Keep the core importable without them
if you can, and import the dependency lazily inside the handler.

## Add an algorithm or a new algorithm version

Algorithms live behind the `AlgorithmRegistry` (`registry.py`). An algorithm is an `Embedder` and an
`Extractor` as defined in `algorithms.py`:

```python
class Embedder(Protocol):
    algorithm_id: str
    def embed(self, audio, bits, keys, profile) -> AudioBuffer: ...   # pure function

class Extractor(Protocol):
    algorithm_id: str
    def extract(self, audio, keys, original=None, profile=None) -> ExtractResult: ...
```

Rules that the existing algorithm follows, and that tests check:

- `embed` is deterministic: same inputs, byte-identical output.
- It raises `InvalidStrength`, `InvalidPayload`, and `InsufficientCapacity` (with capacity and the
  minimum duration) and returns no error value.
- It supports mono and multi-channel audio and preserves sample rate, channel count, and bit depth.
- `extract` returns `ExtractStatus.NOT_FOUND`, not an exception, when nothing is there. A wrong key
  gives `NOT_FOUND`. A failing tag gives `UNVERIFIED`.
- All keyed values come from `DerivedKeys` (HKDF), never from a sum of character codes.

### A new algorithm id (a different method)

1. Create the module, for example `my_algo.py`, with `ALGORITHM_ID = "my-algo-v1"` and the two classes.
2. Register it in `default_algorithm_registry()`:

   ```python
   registry.register("my-algo-v1", MyEmbedder, MyExtractor, header_version=2)
   ```

   `header_version` is the value of the header's algorithm-version field that selects this Extractor.
   Give it a number that no other algorithm uses (`ss-v1` uses 1). Leave it `None` for an algorithm
   without a header, as `dwt-legacy-v1` does.
3. The API accepts the id in the `algorithm` field of an embed request, and the Job stores
   `algorithm_id` and `algorithm_version`. No route changes.
4. Do not change the default (`DEFAULT_ALGORITHM_ID`) in the same change that adds the algorithm.
   Changing the default is a decision with an ADR ([docs/adr](adr/README.md)).
5. The reserved id `qim-v1` is the example of an idea held back until a benchmark justifies it
   (Requirement 6.20). Use `registry.reserve(...)` for an id that you want to hold without code.

### A new version of `ss-v1` (the bit layout or the signal layout changes)

The header's algorithm-version field is how an old file stays readable after the code changes.

1. **Never change what version 1 writes or reads.** Files that exist stay extractable by the version 1
   code path. Add the new behaviour next to it.
2. Add the new version number to the codec. Today `codec.py` has one constant, `ALGORITHM_VERSION = 1`,
   and `_read_header` rejects any other value as `header_decode_failed`. A new version needs the
   header reader to accept the new number and select a layout from it, and the writer to take the
   version as a parameter. Keep the header size, magic, and CRC position, so that one header reader can
   read the version of any file.
3. Add the Embedder and Extractor for the new version as new classes (or a parameterised class) and
   register both with a new `header_version`. The Extractor chosen by the registry from the header must
   be the one that wrote the file.
4. Keep `capacity.py` and the codec in step: the coded length comes from `capacity.coded_symbols`, and a
   test asserts `len(encode(...)) == required_bits(...)` for each profile.
5. Run the Robustness_Suite for the new version and compare it with `ss-v1` on the same corpus. Record
   the Net_Bit_Rate and the recovery rate in [robustness](robustness.md), and update the configured
   profile rates if you adopt it.
6. Update [algorithm](algorithm.md) (layout, header table, parameters) and add an ADR when the change
   alters a decision.

### Tests to add for an algorithm

- Round trip for text, Reference_ID, and image Payloads, and a property test over keys and payloads.
- Determinism: two embeds with the same inputs are byte identical.
- Wrong key gives `not_found`. A modified tag gives `unverified`.
- Insufficient capacity raises with the right numbers.
- Cropping and segment deletion (the extractor's synchronisation).
- An entry in the Robustness_Suite attacks if the algorithm needs a different attack set.

## Profiles and configuration

Profiles are data: `PROFILE_<NAME>_NET_BIT_RATE`, `_STRENGTH`, `_SPREADING_FACTOR`, `_ECC_RATE`, and
`_LOSSY_TOLERANT` override or add a profile (`profiles.py`). A new profile needs no code. The Extractor
must be called with the profile that embedded the Payload. Strength is limited to 0.001 to 0.5.

## Run the Robustness_Suite

```bash
cd backend
python -m watermark_core.robustness --smoke                 # CI subset, gated
python -m watermark_core.robustness --json report.json      # full corpus, all profiles, slow
```

Exit code 0 means the gate passed, 1 that it failed, 2 that the arguments are invalid. MP3 and AAC
attacks need `ffmpeg` and are reported as skipped without it (`--require-ffmpeg` makes a skipped gated
attack fail). The smoke run took about 70 seconds on the machine used to write these docs. The full
run had not finished after more than 30 minutes there, so run it in the background. See
[robustness](robustness.md) for how to read the output.
