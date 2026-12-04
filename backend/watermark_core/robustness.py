"""Robustness_Suite and benchmark (Requirements 6.20, 8.5 to 8.7, 8.14, 16.2, 16.20).

The suite embeds a Payload into a reference corpus, applies attacks, and measures how often the
Extractor recovers the Payload. It reports the measured Net_Bit_Rate and the recovery rate per
Robustness_Profile and per attack.

* The **default Attack_Profile** (MP3 128 kbps, resampling, amplitude scaling, AWGN at 30 dB) is
  gated: for the default Robustness_Profile, every attack in it must reach a recovery rate of at
  least :data:`RECOVERY_THRESHOLD` (95 percent, Requirement 8.5). :func:`enforce_gate` raises
  :class:`RobustnessGateFailure` and the CLI exits non-zero when it does not.
* The other attacks (Requirement 8.6) and the other Robustness_Profiles are measured and
  recorded without a pass threshold (Requirement 8.7).
* MP3 and AAC attacks need ``ffmpeg``. Without it they are reported as skipped, not as failed.
  ``--require-ffmpeg`` turns a skipped attack of the default Attack_Profile into a failure.

The reference corpus is deterministic synthetic audio, so results are reproducible.

Command line: ``python -m watermark_core.robustness [--smoke] [--json PATH]``. The smoke subset
(:data:`SMOKE_CONFIG`) runs the gated part only: the default Robustness_Profile and the default
Attack_Profile on two short clips. Exit code 0 means the gate passed, 1 that it failed, and 2
that the arguments or the configuration are invalid.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess  # noqa: S404  # only used to run ffmpeg with a fixed argument list
import sys
import tempfile
import time
import wave
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np
from scipy import signal

from .algorithms import Embedder, Extractor
from .codec import Payload, encode
from .errors import WatermarkError
from .key_derivation import DerivedKeys, derive
from .profiles import DEFAULT_PROFILE_NAME, RobustnessProfile, load_profiles
from .registry import AlgorithmRegistry, default_algorithm_registry
from .ss_v1_layout import PREAMBLE_BITS, make_layout
from .types import AudioBuffer, ExtractStatus, PayloadType, SourceParams

#: Recovery rate that the default Attack_Profile must reach (Requirement 8.5).
RECOVERY_THRESHOLD = 0.95

#: Sample rate of the reference corpus.
CORPUS_SAMPLE_RATE = 44100

#: Duration of a corpus clip. One copy of a Reference_ID takes about 3.4 s in the ``standard``
#: profile and about 8.4 s in ``robust``, so 20 s holds two ``robust`` copies.
CORPUS_SECONDS = 20.0
SMOKE_SECONDS = 8.0

#: Blind sync search span of the smoke subset. The default Attack_Profile does not cut the
#: start, so the first preamble sits at 0 s and a short span finds it.
SMOKE_SYNC_SPAN_S = 2.0

#: Number of clips in the full corpus and in the smoke subset.
CORPUS_CLIPS = 6
SMOKE_CLIPS = 2

_SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")
_FFMPEG_TIMEOUT_S = 120

Attack = Callable[[AudioBuffer, np.random.Generator], AudioBuffer]


class RobustnessGateFailure(WatermarkError):  # noqa: N818
    """The default Attack_Profile recovery rate is below the threshold."""

    code = "robustness_gate_failed"
    default_message = "The recovery rate of the default Attack_Profile is below the threshold."


class AttackUnavailable(Exception):  # noqa: N818
    """An attack cannot run in this environment, for example ffmpeg is missing."""


# -- attacks ----------------------------------------------------------------------------------


def _with(audio: AudioBuffer, samples: np.ndarray, sample_rate: int | None = None) -> AudioBuffer:
    return AudioBuffer(samples, sample_rate or audio.sample_rate, audio.source)


def ffmpeg_path() -> str | None:
    """Return the path of ``ffmpeg``, or None when it is not installed."""
    return shutil.which("ffmpeg")


def _write_wav(path: Path, audio: AudioBuffer) -> None:
    pcm = np.round(np.clip(audio.samples, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.Wave_write(str(path)) as handle:
        handle.setnchannels(audio.channels)
        handle.setsampwidth(2)
        handle.setframerate(audio.sample_rate)
        handle.writeframes(pcm.T.tobytes())


def _read_wav(path: Path, source: SourceParams) -> AudioBuffer:
    with wave.open(str(path), "rb") as handle:
        channels, rate = handle.getnchannels(), handle.getframerate()
        raw = handle.readframes(handle.getnframes())
    pcm = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    return AudioBuffer(pcm.reshape(-1, channels).T.copy(), rate, source)


def _run_ffmpeg(executable: str, *args: str) -> None:
    command = [executable, "-hide_banner", "-loglevel", "error", "-y", *args]
    try:
        subprocess.run(  # noqa: S603  # fixed argument list, no shell, paths are our own
            command, check=True, capture_output=True, timeout=_FFMPEG_TIMEOUT_S
        )
    except (subprocess.SubprocessError, OSError) as error:
        raise AttackUnavailable(f"ffmpeg failed: {error}") from None


def _codec_roundtrip(codec: str, suffix: str, bitrate: str) -> Attack:
    """Build an attack that encodes with an ffmpeg codec and decodes back to PCM."""

    def attack(audio: AudioBuffer, _rng: np.random.Generator) -> AudioBuffer:
        executable = ffmpeg_path()
        if executable is None:
            raise AttackUnavailable("ffmpeg is not installed")
        with tempfile.TemporaryDirectory(prefix="robustness-") as folder:
            root = Path(folder)
            original, coded, decoded = root / "in.wav", root / f"coded{suffix}", root / "out.wav"
            _write_wav(original, audio)
            _run_ffmpeg(executable, "-i", str(original), "-c:a", codec, "-b:a", bitrate, str(coded))
            _run_ffmpeg(executable, "-i", str(coded), "-c:a", "pcm_s16le", str(decoded))
            return _read_wav(decoded, audio.source)

    return attack


def _identity(audio: AudioBuffer, _rng: np.random.Generator) -> AudioBuffer:
    return audio


def _resample(audio: AudioBuffer, _rng: np.random.Generator) -> AudioBuffer:
    """Resample to 22.05 kHz and back to the original rate."""
    low = audio.sample_rate // 2
    down = signal.resample_poly(audio.samples, low, audio.sample_rate, axis=1)
    back = signal.resample_poly(down, audio.sample_rate, low, axis=1)
    samples = np.zeros_like(audio.samples)
    count = min(samples.shape[1], back.shape[1])
    samples[:, :count] = back[:, :count]
    return _with(audio, np.clip(samples, -1.0, 1.0))


def _scale(factor: float) -> Attack:
    def attack(audio: AudioBuffer, _rng: np.random.Generator) -> AudioBuffer:
        return _with(audio, np.clip(audio.samples * factor, -1.0, 1.0))

    return attack


def _awgn(snr_db: float) -> Attack:
    def attack(audio: AudioBuffer, rng: np.random.Generator) -> AudioBuffer:
        power = float(np.mean(audio.samples**2))
        sigma = math.sqrt(power / (10.0 ** (snr_db / 10.0)))
        noise = rng.normal(0.0, sigma, audio.samples.shape)
        return _with(audio, np.clip(audio.samples + noise, -1.0, 1.0))

    return attack


def _truncate_start(fraction: float) -> Attack:
    def attack(audio: AudioBuffer, _rng: np.random.Generator) -> AudioBuffer:
        return _with(audio, audio.samples[:, int(audio.frames * fraction) :])

    return attack


def _delete_middle(seconds: float) -> Attack:
    def attack(audio: AudioBuffer, _rng: np.random.Generator) -> AudioBuffer:
        length = int(seconds * audio.sample_rate)
        start = max(0, (audio.frames - length) // 2)
        return _with(
            audio, np.concatenate([audio.samples[:, :start], audio.samples[:, start + length :]], 1)
        )

    return attack


def _lowpass(cutoff_hz: float) -> Attack:
    def attack(audio: AudioBuffer, _rng: np.random.Generator) -> AudioBuffer:
        sos = signal.butter(8, cutoff_hz, btype="low", fs=audio.sample_rate, output="sos")
        return _with(audio, signal.sosfiltfilt(sos, audio.samples, axis=1))

    return attack


def _requantise(bits: int) -> Attack:
    def attack(audio: AudioBuffer, _rng: np.random.Generator) -> AudioBuffer:
        levels = 2 ** (bits - 1)
        return _with(audio, np.clip(np.round(audio.samples * levels), -levels, levels - 1) / levels)

    return attack


@dataclass(frozen=True)
class AttackSpec:
    """A named attack."""

    name: str
    description: str
    apply: Attack
    needs_ffmpeg: bool = False


ATTACKS: dict[str, AttackSpec] = {
    spec.name: spec
    for spec in (
        AttackSpec("none", "No attack (control)", _identity),
        AttackSpec(
            "mp3_128k", "MP3 at 128 kbps", _codec_roundtrip("libmp3lame", ".mp3", "128k"), True
        ),
        AttackSpec("aac_128k", "AAC at 128 kbps", _codec_roundtrip("aac", ".m4a", "128k"), True),
        AttackSpec("resample_22k", "Resample to 22.05 kHz and back", _resample),
        AttackSpec("scale_0.5", "Amplitude scaled by 0.5", _scale(0.5)),
        AttackSpec("scale_2.0", "Amplitude scaled by 2.0 (clipped)", _scale(2.0)),
        AttackSpec("awgn_30db", "Additive white Gaussian noise at 30 dB SNR", _awgn(30.0)),
        AttackSpec("truncate_10pct", "First 10 percent removed", _truncate_start(0.10)),
        AttackSpec("delete_1s", "1 s deleted from the middle", _delete_middle(1.0)),
        AttackSpec("lowpass_8k", "Low-pass filter at 8 kHz", _lowpass(8000.0)),
        AttackSpec("requantise_8bit", "Requantised to 8 bits", _requantise(8)),
    )
}

#: The default Attack_Profile (Requirement 8.5). Its recovery rate is gated.
DEFAULT_ATTACK_PROFILE: tuple[str, ...] = ("mp3_128k", "resample_22k", "scale_0.5", "awgn_30db")

#: Attacks that are measured and recorded without a pass threshold (Requirements 8.6 and 8.7).
STRONGER_ATTACKS: tuple[str, ...] = (
    "aac_128k",
    "scale_2.0",
    "truncate_10pct",
    "delete_1s",
    "lowpass_8k",
    "requantise_8bit",
)


# -- corpus -----------------------------------------------------------------------------------


def synthetic_clip(index: int, seconds: float = CORPUS_SECONDS) -> AudioBuffer:
    """Return deterministic music-like mono audio: slow notes with harmonics, plus pink-ish noise.

    The same ``index`` gives the same samples on every platform that has the same numpy.
    """
    rng = np.random.default_rng(10_000 + index)
    count = int(seconds * CORPUS_SAMPLE_RATE)
    note_len = int((0.5 + 0.1 * (index % 3)) * CORPUS_SAMPLE_RATE)
    mix = np.zeros(count)
    for begin in range(0, count, note_len):
        fundamental = 110.0 * 2 ** (rng.integers(0, 24) / 12.0)
        end = min(count, begin + note_len)
        mix[begin:end] = _note(fundamental, end - begin, note_len)
    mix /= max(float(np.max(np.abs(mix))), 1e-9)
    noise = signal.lfilter([1.0], [1.0, -0.95], rng.normal(0.0, 1.0, count))
    noise /= max(float(np.std(noise)), 1e-9)
    samples = 0.3 * mix + 0.03 * noise
    return AudioBuffer(samples[None, :], CORPUS_SAMPLE_RATE, _SOURCE)


def _note(fundamental: float, frames: int, note_len: int) -> np.ndarray:
    """Return a decaying tone with six harmonics, ``frames`` long."""
    local = np.arange(frames) / CORPUS_SAMPLE_RATE
    note_s = note_len / CORPUS_SAMPLE_RATE
    envelope = np.exp(-3.0 * local / note_s) * np.minimum(1.0, local * 200.0)
    tone = sum(np.sin(2 * np.pi * fundamental * h * local) / h for h in range(1, 7))
    return envelope * tone


# -- measurement ------------------------------------------------------------------------------


@dataclass
class AttackResult:
    """Recovery of one attack under one Robustness_Profile."""

    attack: str
    gated: bool
    trials: int = 0
    recovered: int = 0
    skipped: bool = False
    skip_reason: str = ""

    @property
    def recovery_rate(self) -> float | None:
        """Fraction of trials that recovered the exact Payload, or None when skipped."""
        if self.skipped or self.trials == 0:
            return None
        return self.recovered / self.trials

    @property
    def passed(self) -> bool | None:
        """Gate result, or None when the attack has no pass threshold or was skipped."""
        rate = self.recovery_rate
        if not self.gated or rate is None:
            return None
        return rate >= RECOVERY_THRESHOLD


@dataclass
class ProfileReport:
    """Measured values of one Robustness_Profile."""

    profile: str
    strength: float
    configured_net_bit_rate: float
    measured_net_bit_rate: float
    channel_bit_rate: float
    gated: bool
    results: list[AttackResult] = field(default_factory=list)


@dataclass
class RobustnessReport:
    """Result of a suite run."""

    algorithm_id: str
    clips: int
    clip_seconds: float
    ffmpeg_available: bool
    profiles: list[ProfileReport] = field(default_factory=list)
    elapsed_s: float = 0.0

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serialisable form of the report."""
        data = asdict(self)
        for profile, original in zip(data["profiles"], self.profiles, strict=True):
            for result, source in zip(profile["results"], original.results, strict=True):
                result["recovery_rate"] = source.recovery_rate
                result["passed"] = source.passed
        return data

    def gate_failures(self, require_ffmpeg: bool = False) -> list[str]:
        """Describe every gated attack that is below the threshold (or skipped, if required)."""
        failures: list[str] = []
        for profile in self.profiles:
            for result in profile.results:
                if not result.gated:
                    continue
                if result.skipped:
                    if require_ffmpeg:
                        failures.append(f"{profile.profile}/{result.attack}: skipped")
                elif result.passed is False:
                    failures.append(
                        f"{profile.profile}/{result.attack}: recovery "
                        f"{result.recovery_rate:.0%} < {RECOVERY_THRESHOLD:.0%}"
                    )
        return failures

    def render(self) -> str:
        """Return a plain-text table."""
        lines = [
            f"Robustness_Suite: {self.algorithm_id}, {self.clips} clips of "
            f"{self.clip_seconds:g} s, ffmpeg {'available' if self.ffmpeg_available else 'missing'}"
        ]
        for profile in self.profiles:
            kind = "gated" if profile.gated else "recorded, no threshold"
            lines.append(
                f"\nProfile {profile.profile} ({kind}, strength {profile.strength:g}): "
                f"Net_Bit_Rate {profile.measured_net_bit_rate:.1f} bit/s for a Reference_ID, "
                f"channel {profile.channel_bit_rate:.1f} coded bit/s "
                f"(configured {profile.configured_net_bit_rate:.1f})"
            )
            for result in profile.results:
                if result.skipped:
                    status = f"skipped ({result.skip_reason})"
                else:
                    flag = {True: "PASS", False: "FAIL", None: ""}[result.passed]
                    status = (
                        f"{result.recovered}/{result.trials} = {result.recovery_rate:.0%} {flag}"
                    ).strip()
                lines.append(f"  {result.attack:<16} {status}")
        lines.append(f"\nElapsed {self.elapsed_s:.1f} s")
        return "\n".join(lines)


def enforce_gate(report: RobustnessReport, require_ffmpeg: bool = False) -> None:
    """Raise :class:`RobustnessGateFailure` when a gated attack is below the threshold."""
    failures = report.gate_failures(require_ffmpeg)
    if failures:
        raise RobustnessGateFailure("; ".join(failures))


def channel_bit_rate(audio: AudioBuffer, profile: RobustnessProfile) -> float:
    """Return the coded bits per second that the embedder writes into ``audio``.

    This is the measured counterpart of ``RobustnessProfile.net_bit_rate``, which the
    Capacity_Estimator compares with coded bits (Requirement 16.2).
    """
    layout = make_layout(audio.sample_rate, audio.frames, profile.spreading_factor)
    return layout.slots / audio.duration_s


def measure_net_bit_rate(audio: AudioBuffer, payload: Payload, profile: RobustnessProfile) -> float:
    """Return the Payload bits per second that one copy of ``payload`` delivers.

    This follows the Net_Bit_Rate definition: one copy is the preamble plus the coded header,
    body, and Integrity_Tag, so the result is Payload bits divided by the copy duration.
    """
    copy_bits = PREAMBLE_BITS + encode(payload, derive("net-bit-rate"), profile.ecc_rate).size
    return _payload_bits(payload) * channel_bit_rate(audio, profile) / copy_bits


def _payload_bits(payload: Payload) -> int:
    if payload.payload_type is PayloadType.REFERENCE:
        return 64
    if payload.payload_type is PayloadType.TEXT:
        return len(str(payload.data).encode("utf-8")) * 8
    raise ValueError("the benchmark measures Reference_ID and text Payloads only")


def corpus_payload(clip: int) -> Payload:
    """Return the deterministic Reference_ID Payload embedded into corpus clip ``clip``."""
    rng = np.random.default_rng(30_000 + clip)
    return Payload.reference(int(rng.integers(0, 2**63, dtype=np.uint64)) * 2 + 1)


def corpus_keys(clip: int) -> DerivedKeys:
    """Return the deterministic keys used for corpus clip ``clip``."""
    return derive(f"robustness-key-{clip}")


@dataclass(frozen=True)
class SuiteConfig:
    """What a suite run covers.

    ``profile_names`` None means every profile. ``attack_names`` None means the control, the
    default Attack_Profile, and the stronger attacks. ``strength`` overrides the strength of
    every selected profile, for tuning. ``sync_span_s`` shortens the ``ss-v1`` blind
    synchronisation search; None keeps the production value. A shorter span only finds fewer
    preambles, so it never overstates recovery, and it makes the smoke subset fast enough for CI.
    """

    profile_names: tuple[str, ...] | None = None
    clips: int = CORPUS_CLIPS
    clip_seconds: float = CORPUS_SECONDS
    attack_names: tuple[str, ...] | None = None
    strength: float | None = None
    sync_span_s: float | None = None

    def attacks(self) -> tuple[str, ...]:
        """Return the attack names, rejecting unknown ones."""
        names = self.attack_names or ("none", *DEFAULT_ATTACK_PROFILE, *STRONGER_ATTACKS)
        unknown = [name for name in names if name not in ATTACKS]
        if unknown:
            raise ValueError(f"unknown attacks: {', '.join(unknown)}")
        return tuple(names)


#: The CI smoke subset: the gated part only, on a small corpus (Requirement 8.14).
SMOKE_CONFIG = SuiteConfig(
    profile_names=(DEFAULT_PROFILE_NAME,),
    clips=SMOKE_CLIPS,
    clip_seconds=SMOKE_SECONDS,
    attack_names=DEFAULT_ATTACK_PROFILE,
    sync_span_s=SMOKE_SYNC_SPAN_S,
)


@dataclass(frozen=True)
class _Marked:
    """A watermarked corpus clip and what it carries."""

    clip: int
    audio: AudioBuffer
    payload: Payload


@dataclass(frozen=True)
class _ProfileRun:
    """Measures one Robustness_Profile over the corpus."""

    name: str
    profile: RobustnessProfile
    embedder: Embedder
    extractor: Extractor

    @property
    def gated(self) -> bool:
        """Whether this is the default Robustness_Profile, the only one with a threshold."""
        return self.name == DEFAULT_PROFILE_NAME

    def run(self, corpus: Sequence[AudioBuffer], attacks: Sequence[str]) -> ProfileReport:
        """Embed into every clip, apply every attack, and return the measured values."""
        results = [AttackResult(a, self.gated and a in DEFAULT_ATTACK_PROFILE) for a in attacks]
        for clip, audio in enumerate(corpus):
            marked = self._embed(clip, audio)
            for result in results:
                self._measure(result, ATTACKS[result.attack], marked)
        return ProfileReport(
            profile=self.name,
            strength=self.profile.strength,
            configured_net_bit_rate=self.profile.net_bit_rate,
            measured_net_bit_rate=measure_net_bit_rate(corpus[0], corpus_payload(0), self.profile),
            channel_bit_rate=channel_bit_rate(corpus[0], self.profile),
            gated=self.gated,
            results=results,
        )

    def _embed(self, clip: int, audio: AudioBuffer) -> _Marked:
        payload, keys = corpus_payload(clip), corpus_keys(clip)
        bits = encode(payload, keys, self.profile.ecc_rate)
        return _Marked(clip, self.embedder.embed(audio, bits, keys, self.profile), payload)

    def _measure(self, result: AttackResult, attack: AttackSpec, marked: _Marked) -> None:
        if result.skipped:
            return
        try:
            attacked = attack.apply(marked.audio, np.random.default_rng(20_000 + marked.clip))
        except AttackUnavailable as error:
            result.skipped, result.skip_reason = True, str(error)
            result.trials = result.recovered = 0
            return
        # The Extractor is a Protocol whose body is "...", so pylint infers None here.
        found = self.extractor.extract(  # pylint: disable=assignment-from-no-return
            attacked, corpus_keys(marked.clip), None, self.profile
        )
        recovered = found.status is ExtractStatus.VERIFIED and found.payload == marked.payload.data
        result.trials += 1
        result.recovered += int(recovered)


def run_suite(
    config: SuiteConfig | None = None,
    profiles: Mapping[str, RobustnessProfile] | None = None,
    registry: AlgorithmRegistry | None = None,
) -> RobustnessReport:
    """Embed into the corpus, apply the attacks, and measure recovery.

    Only the default Robustness_Profile is gated, and only for the attacks of the default
    Attack_Profile. ``profiles`` defaults to :func:`load_profiles`, and ``registry`` to the
    default Algorithm_Registry, whose default algorithm is measured.
    """
    started = time.monotonic()
    config = config or SuiteConfig()
    attacks = config.attacks()
    table = dict(profiles) if profiles is not None else load_profiles()
    names = config.profile_names or tuple(sorted(table))
    registry = registry or default_algorithm_registry()
    embedder = registry.get_embedder()
    report = RobustnessReport(
        embedder.algorithm_id, config.clips, config.clip_seconds, ffmpeg_path() is not None
    )
    corpus = [synthetic_clip(index, config.clip_seconds) for index in range(config.clips)]
    for name in names:
        profile = table[name]
        if config.strength is not None:
            profile = profile.with_strength(config.strength)
        options = {} if config.sync_span_s is None else {"sync_span_s": config.sync_span_s}
        extractor = registry.get_extractor(registry.default_id, **options)
        run = _ProfileRun(name, profile, embedder, extractor)
        report.profiles.append(run.run(corpus, attacks))
    report.elapsed_s = time.monotonic() - started
    return report


# -- command line -----------------------------------------------------------------------------


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m watermark_core.robustness",
        description="Measure Net_Bit_Rate and recovery rate, and gate the default Attack_Profile.",
    )
    parser.add_argument("--smoke", action="store_true", help="small subset for CI")
    parser.add_argument("--clips", type=int, help="number of corpus clips")
    parser.add_argument("--seconds", type=float, help="duration of each clip in seconds")
    parser.add_argument("--profiles", nargs="+", help="profile names (default: all)")
    parser.add_argument("--attacks", nargs="+", choices=sorted(ATTACKS), help="attack names")
    parser.add_argument("--strength", type=float, help="override the strength of every profile")
    parser.add_argument(
        "--sync-span", type=float, help="blind sync search span in seconds (default: production)"
    )
    parser.add_argument("--json", type=Path, help="write the report as JSON to this path")
    parser.add_argument(
        "--require-ffmpeg",
        action="store_true",
        help="fail when an attack of the default Attack_Profile is skipped for lack of ffmpeg",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the suite. Return 0 when the gate passes, 1 when it fails, 2 for bad arguments."""
    args = _parse(argv)
    base = SMOKE_CONFIG if args.smoke else SuiteConfig()
    config = replace(
        base,
        profile_names=tuple(args.profiles) if args.profiles else base.profile_names,
        clips=base.clips if args.clips is None else args.clips,
        clip_seconds=base.clip_seconds if args.seconds is None else args.seconds,
        attack_names=tuple(args.attacks) if args.attacks else base.attack_names,
        strength=args.strength,
        sync_span_s=base.sync_span_s if args.sync_span is None else args.sync_span,
    )
    if config.clips < 1 or not config.clip_seconds > 0:
        print("error: clips and seconds must be positive", file=sys.stderr)
        return 2
    try:
        report = run_suite(config)
    except (ValueError, KeyError, WatermarkError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(report.render())
    if args.json:
        args.json.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    failures = report.gate_failures(args.require_ffmpeg)
    for failure in failures:
        print(f"GATE FAILED: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
