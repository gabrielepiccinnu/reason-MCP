import json

import numpy as np
import pytest
import soundfile as sf

from reason_mcp import audio

RATE = 44100


def sine(freq, amplitude=0.5, seconds=2.0, rate=RATE):
    return amplitude * np.sin(2 * np.pi * freq * np.arange(round(seconds * rate)) / rate)


def save(path, *channels, subtype="PCM_24", rate=RATE):
    sf.write(str(path), np.column_stack(channels), rate, subtype=subtype,
             format="AIFF" if path.suffix == ".aif" else "WAV")
    return path


def hits(beats, bpm, total, shift_ms=0.0, tone=1000, decay=0.03):
    """Decaying tones that start at full level, on silence."""
    x = np.zeros(round(total * 60 / bpm * RATE))
    t = np.arange(round(0.3 * RATE)) / RATE
    hit = 0.5 * np.cos(2 * np.pi * tone * t) * np.exp(-t / decay)
    for beat in beats:
        at = round((beat * 60 / bpm + shift_ms / 1000) * RATE)
        part = x[at:at + len(hit)]
        part += hit[:len(part)]
    return x


@pytest.mark.parametrize("name", ["x.aif", "x.wav"])
@pytest.mark.parametrize("subtype", ["PCM_16", "PCM_24", "FLOAT"])
@pytest.mark.parametrize("channels", [1, 2])
def test_formats(tmp_path, name, subtype, channels):
    m = audio.measure(save(tmp_path / name, *[sine(1000)] * channels, subtype=subtype))
    assert (m["sample_rate"], m["channels"], m["duration_s"]) == (RATE, channels, 2.0)
    assert m["peak_db"] == pytest.approx(-6.02, abs=0.02)
    assert m["rms_db"] == pytest.approx(-9.03, abs=0.02)
    assert m["crest_db"] == pytest.approx(3.01, abs=0.02)
    assert m["bands_db"]["1000-2000"] < 0  # the tone sits on the edge of two bands
    json.dumps(m, allow_nan=False)


def test_bands_hold_the_energy_of_their_tones(tmp_path):
    m = audio.measure(save(tmp_path / "x.wav", sine(50, 0.5) + sine(3000, 0.05)))
    assert m["bands_db"]["40-60"] == pytest.approx(-9.03, abs=0.05)
    assert m["bands_db"]["2000-5000"] == pytest.approx(-29.03, abs=0.05)
    assert m["bands_db"]["250-500"] < -60


def test_bands_add_up_to_the_rms(tmp_path):
    spectrum = np.fft.rfft(np.random.default_rng(1).normal(0, 0.1, RATE))
    spectrum[:30] = spectrum[19000:] = 0
    m = audio.measure(save(tmp_path / "x.wav", np.fft.irfft(spectrum), subtype="FLOAT"))
    total = 10 * np.log10(sum(10 ** (v / 10) for v in m["bands_db"].values()))
    assert total == pytest.approx(m["rms_db"], abs=0.03)


def test_bands_above_half_the_sample_rate_are_none(tmp_path):
    m = audio.measure(save(tmp_path / "x.wav", sine(440, rate=16000), rate=16000))
    assert m["bands_db"]["10000-20000"] is None and m["bands_db"]["5000-10000"] is not None


def test_stereo_dc_and_clipping(tmp_path):
    a, b = sine(100), sine(150)
    correlation = lambda *c: audio.measure(save(tmp_path / "x.wav", *c))["stereo_correlation"]
    assert correlation(a, a) == 1
    assert correlation(a, -a) == -1
    assert correlation(a, b) == pytest.approx(0, abs=0.01)
    assert correlation(a) is None and correlation(a, a * 0) is None
    # Opposite channels vanish in mono but still have energy.
    assert audio.measure(save(tmp_path / "x.wav", a, -a))["bands_db"]["60-120"] == pytest.approx(-9.03, abs=0.1)
    assert audio.measure(save(tmp_path / "x.wav", a + 0.1, a))["dc_offset"] == pytest.approx([0.1, 0], abs=1e-5)
    x = np.zeros(1000)
    x[10:13], x[20:22] = 1.5, -1.5
    for subtype in ("PCM_16", "PCM_24", "FLOAT"):
        assert audio.measure(save(tmp_path / "x.wav", x, subtype=subtype))["clipped_samples"] == 5


def test_bars(tmp_path):
    bar = 2.0  # seconds at 120 BPM
    x = np.concatenate([sine(100, 0.5, bar), sine(100, 0.05, bar), sine(100, 0.5, bar / 2), [0.0]])
    m = audio.measure(save(tmp_path / "x.wav", x), bpm=120)
    assert m["beats"] == 10
    assert m["rms_per_bar_db"] == pytest.approx([-9.03, -29.03, -9.03], abs=0.02)


def test_silence_and_bad_input(tmp_path):
    quiet = save(tmp_path / "x.wav", np.zeros(RATE), np.zeros(RATE))
    m = audio.measure(quiet, bpm=120)
    json.dumps(m, allow_nan=False)
    assert m["rms_db"] == audio.FLOOR_DB
    assert audio.grid_error(quiet, 120)["count"] == 0
    assert audio.loop_seam(quiet)["clean"]
    with pytest.raises(ValueError, match="silent"):
        audio.compare(quiet, quiet)
    with pytest.raises(ValueError, match="bpm"):
        audio.measure(quiet, bpm=0)
    with pytest.raises(ValueError, match="no audio"):
        audio.measure(save(tmp_path / "empty.wav", np.zeros(0)))


def test_compare_separates_gain_from_tone(tmp_path):
    low, high = sine(50, 0.2), sine(3000, 0.2)
    a = save(tmp_path / "a.wav", low + high)
    louder = audio.compare(a, save(tmp_path / "b.wav", 2 * (low + high)), bpm=120)
    assert louder["rms_difference_db"] == louder["peak_difference_db"] == pytest.approx(6.02, abs=0.01)
    assert louder["bands_difference_db"]["40-60"] == pytest.approx(6.02, abs=0.01)
    assert louder["matched_bands_difference_db"]["40-60"] == pytest.approx(0, abs=0.01)
    assert louder["matched_peak_difference_db"] == pytest.approx(0, abs=0.01)
    assert louder["rms_per_bar_difference_db"] == pytest.approx([6.02], abs=0.01)
    # Power of the highs x4, total x2.5: 6.02 dB raw, 3.98 of it from the level.
    brighter = audio.compare(a, save(tmp_path / "b.wav", low + 2 * high))
    assert brighter["bands_difference_db"]["40-60"] == pytest.approx(0, abs=0.01)
    assert brighter["matched_bands_difference_db"]["40-60"] == pytest.approx(-3.98, abs=0.01)
    assert brighter["matched_bands_difference_db"]["2000-5000"] == pytest.approx(2.04, abs=0.01)


@pytest.mark.parametrize("tone, decay", [(1000, 0.03), (50, 0.1), (6000, 0.3)])
@pytest.mark.parametrize("shift", [0, 7])
def test_grid_error_finds_the_shift(tmp_path, tone, decay, shift):
    beats = [0, 1, 2.5, 3.25, 5, 6.75]
    g = audio.grid_error(save(tmp_path / "x.wav", hits(beats, 134, 8, shift, tone, decay)), 134)
    assert [b for b, _ in g["onsets"]] == pytest.approx([b + shift * 134 / 60000 for b in beats], abs=0.002)
    assert g["median_ms"] == pytest.approx(shift, abs=0.5)
    assert g["max_abs_ms"] == pytest.approx(shift, abs=0.5)


def test_grid_error_shows_one_early_hit(tmp_path):
    x = hits([1, 2, 3], 120, 6) + hits([4], 120, 6, -12)
    g = audio.grid_error(save(tmp_path / "x.wav", x), 120)
    assert g["count"] == 4 and g["grid_step_ms"] == 125
    assert g["median_ms"] == pytest.approx(0, abs=0.1)
    assert g["max_abs_ms"] == pytest.approx(12, abs=0.1)
    assert g["onsets"][-1][1] == pytest.approx(-12, abs=0.1)


def test_tail_wrapped_to_the_start_of_a_loop_is_not_a_hit(tmp_path):
    x = hits([1, 3.9], 120, 4, tone=6000, decay=0.3)
    x[:RATE // 4] += x[-1] * np.exp(-np.arange(RATE // 4) / RATE / 0.3) * np.cos(np.arange(RATE // 4))
    path = save(tmp_path / "x.wav", x)
    assert abs(x[0]) > 0.02
    assert [round(b, 1) for b, _ in audio.grid_error(path, 120)["onsets"]] == [1.0, 3.9]


def test_grid_division(tmp_path):
    path = save(tmp_path / "x.wav", hits([1 / 3, 2 / 3, 1], 120, 2))
    assert audio.grid_error(path, 120, division=3)["max_abs_ms"] < 0.1
    assert audio.grid_error(path, 120, division=4)["max_abs_ms"] == pytest.approx(41.67, abs=0.1)


def test_loop_seam(tmp_path):
    seam = lambda *c: audio.loop_seam(save(tmp_path / "x.wav", *c))
    whole, cut = sine(100, seconds=1), sine(100, seconds=1.0025)  # the second ends on a crest
    assert seam(whole)["clean"]
    bad = seam(cut)
    assert not bad["clean"]
    assert bad["jump"] == pytest.approx(0.5, abs=0.001) and bad["ratio"] > 40
    # A click in one channel is enough.
    one = seam(cut * 0, cut)
    assert not one["clean"] and one["jump"] == pytest.approx(0.5, abs=0.001)
    # Noise jumps everywhere, so its seam is no worse than the rest.
    noise = np.random.default_rng(2).normal(0, 0.1, RATE)
    assert seam(noise)["clean"]
