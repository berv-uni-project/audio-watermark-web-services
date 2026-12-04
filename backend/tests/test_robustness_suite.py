"""Tests of the Robustness_Suite itself (Requirements 8.5 to 8.7, 8.14, 16.2, 16.20).

The attacks and the report are checked with small inputs. The end-to-end runs use one short
clip and a short synchronisation span so that they stay fast; the full benchmark runs through
``python -m watermark_core.robustness``.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from watermark_core import (
    AudioBuffer,
    SourceParams,
    codec,
    derive,
    get_profile,
    robustness,
)
from watermark_core.robustness import (
    ATTACKS,
    DEFAULT_ATTACK_PROFILE,
    RECOVERY_THRESHOLD,
    STRONGER_ATTACKS,
    AttackResult,
    AttackUnavailable,
    ProfileReport,
    RobustnessGateFailure,
    RobustnessReport,
    SuiteConfig,
    enforce_gate,
    run_suite,
    synthetic_clip,
)

RATE = 44100
SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")
_HAS_FFMPEG = robustness.ffmpeg_path() is not None


def _noise(seconds: float = 2.0, channels: int = 2, level: float = 0.2) -> AudioBuffer:
    rng = np.random.default_rng(5)
    return AudioBuffer(rng.normal(0.0, level, (channels, int(seconds * RATE))), RATE, SOURCE)


def _attack(name: str, audio: AudioBuffer) -> AudioBuffer:
    return ATTACKS[name].apply(audio, np.random.default_rng(1))


def _config(*attacks: str) -> SuiteConfig:
    return SuiteConfig(clips=1, clip_seconds=6.0, attack_names=attacks, sync_span_s=1.0)


def _report(*results: AttackResult) -> RobustnessReport:
    report = RobustnessReport("ss-v1", 1, 1.0, False)
    report.profiles.append(ProfileReport("standard", 0.02, 100.0, 18.0, 170.0, True, list(results)))
    return report


# -- attack set -------------------------------------------------------------------------------


def test_attack_set_and_default_attack_profile_match_the_requirements() -> None:
    assert set(DEFAULT_ATTACK_PROFILE) == {"mp3_128k", "resample_22k", "scale_0.5", "awgn_30db"}
    expected = {
        "mp3_128k",
        "aac_128k",
        "resample_22k",
        "scale_0.5",
        "scale_2.0",
        "awgn_30db",
        "truncate_10pct",
        "delete_1s",
        "lowpass_8k",
        "requantise_8bit",
    }
    assert expected <= set(ATTACKS)
    assert set(DEFAULT_ATTACK_PROFILE).isdisjoint(STRONGER_ATTACKS)
    assert expected == set(DEFAULT_ATTACK_PROFILE) | set(STRONGER_ATTACKS)
    assert robustness.SMOKE_CONFIG.attack_names == DEFAULT_ATTACK_PROFILE
    assert robustness.SMOKE_CONFIG.profile_names == ("standard",)
    assert {name for name, spec in ATTACKS.items() if spec.needs_ffmpeg} == {
        "mp3_128k",
        "aac_128k",
    }


def test_scaling_multiplies_and_clips() -> None:
    audio = _noise()
    half = _attack("scale_0.5", audio)
    np.testing.assert_allclose(half.samples, audio.samples * 0.5)
    double = _attack("scale_2.0", audio)
    assert np.max(np.abs(double.samples)) <= 1.0


def test_awgn_has_30_db_snr_and_is_deterministic() -> None:
    audio = _noise()
    attacked = _attack("awgn_30db", audio)
    noise = attacked.samples - audio.samples
    snr = 10 * np.log10(np.sum(audio.samples**2) / np.sum(noise**2))
    assert snr == pytest.approx(30.0, abs=0.2)
    np.testing.assert_array_equal(attacked.samples, _attack("awgn_30db", audio).samples)


def test_truncation_and_deletion_shorten_the_audio() -> None:
    audio = _noise(seconds=4.0)
    truncated = _attack("truncate_10pct", audio)
    assert truncated.frames == audio.frames - int(audio.frames * 0.1)
    np.testing.assert_array_equal(truncated.samples, audio.samples[:, -truncated.frames :])
    deleted = _attack("delete_1s", audio)
    assert deleted.frames == audio.frames - RATE


def test_resampling_keeps_rate_length_and_low_band() -> None:
    audio = _attack("lowpass_8k", _noise())  # content below 11 kHz survives 22.05 kHz
    attacked = _attack("resample_22k", audio)
    assert attacked.sample_rate == RATE
    assert attacked.samples.shape == audio.samples.shape
    middle = slice(RATE // 10, -RATE // 10)
    error = attacked.samples[:, middle] - audio.samples[:, middle]
    assert np.sqrt(np.mean(error**2)) < 0.05 * np.sqrt(np.mean(audio.samples**2))


def test_lowpass_removes_energy_above_8_khz() -> None:
    audio = _noise(channels=1)
    attacked = _attack("lowpass_8k", audio)
    spectrum = np.abs(np.fft.rfft(attacked.samples[0]))
    freqs = np.fft.rfftfreq(audio.frames, 1 / RATE)
    before = np.abs(np.fft.rfft(audio.samples[0]))
    high = freqs > 10_000
    assert np.sum(spectrum[high] ** 2) < 1e-4 * np.sum(before[high] ** 2)


def test_requantisation_uses_256_levels() -> None:
    attacked = _attack("requantise_8bit", _noise())
    levels = np.unique(np.round(attacked.samples * 128))
    assert levels.min() >= -128
    assert levels.max() <= 127
    np.testing.assert_allclose(attacked.samples * 128, np.round(attacked.samples * 128))


def test_codec_attacks_report_unavailable_without_ffmpeg(monkeypatch) -> None:
    monkeypatch.setattr(robustness, "ffmpeg_path", lambda: None)
    for name in ("mp3_128k", "aac_128k"):
        with pytest.raises(AttackUnavailable, match="ffmpeg"):
            _attack(name, _noise(seconds=0.5))


@pytest.mark.skipif(not _HAS_FFMPEG, reason="ffmpeg is not installed")
@pytest.mark.parametrize("name", ["mp3_128k", "aac_128k"])
def test_codec_attacks_round_trip_through_ffmpeg(name: str) -> None:
    audio = _attack("lowpass_8k", _noise(seconds=1.0))
    attacked = _attack(name, audio)
    assert attacked.sample_rate == RATE
    assert attacked.channels == audio.channels
    assert attacked.frames >= audio.frames  # encoders add priming samples, never remove audio


# -- corpus -----------------------------------------------------------------------------------


def test_corpus_is_deterministic_and_in_range() -> None:
    first, again, other = synthetic_clip(0, 2.0), synthetic_clip(0, 2.0), synthetic_clip(1, 2.0)
    np.testing.assert_array_equal(first.samples, again.samples)
    assert not np.array_equal(first.samples, other.samples)
    assert first.sample_rate == robustness.CORPUS_SAMPLE_RATE
    assert first.frames == int(2.0 * robustness.CORPUS_SAMPLE_RATE)
    assert np.max(np.abs(first.samples)) <= 1.0


def test_corpus_payload_is_deterministic() -> None:
    assert robustness.corpus_payload(3) == robustness.corpus_payload(3)
    assert robustness.corpus_payload(3) != robustness.corpus_payload(4)


# -- report and gate --------------------------------------------------------------------------


def test_gate_passes_at_threshold_and_fails_below() -> None:
    trials = 20
    at_threshold = int(RECOVERY_THRESHOLD * trials)
    enforce_gate(_report(AttackResult("awgn_30db", True, trials, at_threshold)))
    below = _report(AttackResult("awgn_30db", True, trials, at_threshold - 1))
    with pytest.raises(RobustnessGateFailure, match="awgn_30db"):
        enforce_gate(below)


def test_ungated_attacks_have_no_threshold() -> None:
    report = _report(AttackResult("lowpass_8k", False, 10, 0))
    assert report.profiles[0].results[0].passed is None
    enforce_gate(report)


def test_skipped_gated_attack_fails_only_when_ffmpeg_is_required() -> None:
    skipped = AttackResult("mp3_128k", True, skipped=True, skip_reason="ffmpeg is not installed")
    report = _report(skipped)
    assert skipped.recovery_rate is None
    enforce_gate(report)
    with pytest.raises(RobustnessGateFailure, match="skipped"):
        enforce_gate(report, require_ffmpeg=True)


def test_report_serialises_rates_and_renders_every_attack() -> None:
    report = _report(
        AttackResult("scale_0.5", True, 4, 4),
        AttackResult("lowpass_8k", False, 4, 1),
        AttackResult("mp3_128k", True, skipped=True, skip_reason="ffmpeg is not installed"),
    )
    data = json.loads(json.dumps(report.to_dict()))
    results = data["profiles"][0]["results"]
    assert [r["recovery_rate"] for r in results] == [1.0, 0.25, None]
    assert [r["passed"] for r in results] == [True, None, None]
    assert data["profiles"][0]["measured_net_bit_rate"] == 18.0
    text = report.render()
    assert "PASS" in text
    assert "skipped (ffmpeg is not installed)" in text


def test_measured_net_bit_rate_follows_the_layout() -> None:
    profile = get_profile("standard")
    clip = synthetic_clip(0, 4.0)
    payload = robustness.corpus_payload(0)
    channel = robustness.channel_bit_rate(clip, profile)
    net = robustness.measure_net_bit_rate(clip, payload, profile)
    copy_bits = 32 + codec.encode(payload, derive("x"), profile.ecc_rate).size
    assert net == pytest.approx(64 * channel / copy_bits)
    assert 0 < net < channel


# -- end to end -------------------------------------------------------------------------------


@pytest.mark.slow
def test_run_suite_gates_only_the_default_profile_and_default_attacks() -> None:
    """A strong ``standard`` profile passes; the ungated profile and attack are only recorded."""
    standard = get_profile("standard").with_strength(0.3)  # still SNR-clamped to 30 dB
    other = replace(standard, name="other")
    report = run_suite(
        _config("none", "scale_0.5", "lowpass_8k"),
        profiles={"standard": standard, "other": other},
    )
    by_name = {p.profile: p for p in report.profiles}
    assert by_name["standard"].gated
    assert not by_name["other"].gated
    gated = {r.attack: r.gated for r in by_name["standard"].results}
    assert gated == {"none": False, "scale_0.5": True, "lowpass_8k": False}
    assert all(not r.gated for r in by_name["other"].results)
    scale = next(r for r in by_name["standard"].results if r.attack == "scale_0.5")
    assert scale.recovery_rate == 1.0
    assert by_name["standard"].measured_net_bit_rate > 0
    enforce_gate(report)


def test_run_suite_gate_fails_for_a_weak_default_profile() -> None:
    weak = get_profile("standard").with_strength(0.001)
    report = run_suite(
        _config("awgn_30db"),
        profiles={"standard": weak},
    )
    assert report.profiles[0].results[0].recovery_rate == 0.0
    with pytest.raises(RobustnessGateFailure):
        enforce_gate(report)


def test_run_suite_skips_codec_attacks_cleanly_without_ffmpeg(monkeypatch) -> None:
    monkeypatch.setattr(robustness, "ffmpeg_path", lambda: None)
    report = run_suite(
        _config("mp3_128k", "aac_128k"),
        profiles={"standard": get_profile("standard")},
    )
    assert not report.ffmpeg_available
    assert all(r.skipped and r.trials == 0 for r in report.profiles[0].results)
    assert report.gate_failures() == []
    assert report.gate_failures(require_ffmpeg=True) == ["standard/mp3_128k: skipped"]


# -- command line -----------------------------------------------------------------------------


def test_cli_rejects_bad_arguments() -> None:
    assert robustness.main(["--clips", "0"]) == 2
    assert robustness.main(["--profiles", "no-such-profile", "--clips", "1"]) == 2


@pytest.mark.slow
def test_cli_writes_json_and_exits_non_zero_when_the_gate_fails(tmp_path: Path, capsys) -> None:
    out = tmp_path / "report.json"
    code = robustness.main(
        [
            "--smoke",
            "--clips",
            "1",
            "--seconds",
            "6",
            "--strength",
            "0.001",
            "--attacks",
            "scale_0.5",
            "--json",
            str(out),
        ]
    )
    assert code == 1
    assert "GATE FAILED" in capsys.readouterr().err
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["profiles"][0]["profile"] == "standard"
    assert data["profiles"][0]["results"][0]["passed"] is False
