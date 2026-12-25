"""Check exported audio by numbers.

Levels are in dB relative to full scale; RMS and band energies are mean power over all channels, so a
full-scale sine measures -3 dB and the bands add up to the RMS. Results are plain JSON values.
"""

from pathlib import Path

import numpy as np
import soundfile as sf

BANDS = ((20, 40), (40, 60), (60, 120), (120, 250), (250, 500), (500, 1000), (1000, 2000), (2000, 5000),
         (5000, 10000), (10000, 20000))
FLOOR_DB = -144.0  # reported for silence, where dB would be minus infinity
FULL_SCALE = 1 - 2 ** -15  # largest positive 16-bit value
BEATS_PER_BAR = 4


def _load(path):
    """Samples as (frames, channels) floats, full scale = 1, and the sample rate."""
    x, rate = sf.read(str(Path(path).expanduser()), dtype="float64", always_2d=True)
    if not len(x):
        raise ValueError(f"{path} contains no audio")
    if not np.isfinite(x).all():
        raise ValueError(f"{path} contains invalid samples (NaN or infinity)")
    return x, rate


def _check_bpm(bpm):
    if not bpm > 0:
        raise ValueError("bpm must be greater than 0")


def _db(power):
    return max(10 * np.log10(power), FLOOR_DB) if power > 0 else FLOOR_DB


def _round(value, digits=2):
    return None if value is None else round(float(value), digits) + 0.0  # + 0.0 turns -0.0 into 0.0


def _bands(x, rate):
    """Energy per band in dB, None for a band wholly above half the sample rate."""
    size = 2 ** round(np.log2(rate * 1.5))  # under 1 Hz per bin, so a bass note next to an edge stays in its band
    hop = size // 4
    window = np.sin(np.pi * np.arange(size) / size) ** 2
    # The squared windows add up to 1.5 everywhere, so the bands keep the exact energy of the file.
    padded = np.pad(x, ((size - hop, size), (0, 0)))
    power = np.zeros(size // 2 + 1)
    for start in range(0, len(padded) - size + 1, hop):
        frame = padded[start:start + size] * window[:, None]
        power += (np.abs(np.fft.rfft(frame, axis=0)) ** 2).sum(axis=1)
    power *= 2 / (size * 1.5 * x.size)
    freq = np.fft.rfftfreq(size, 1 / rate)
    return [_db(power[(freq >= low) & (freq < high)].sum()) if low < rate / 2 else None for low, high in BANDS]


def _levels(x, rate):
    return _db(np.abs(x).max() ** 2), _db((x ** 2).mean()), _bands(x, rate)


def _bar_rms(x, rate, bpm):
    """RMS dB per 4/4 bar. The last one may be partial; a leftover under 1% of a bar is ignored."""
    bar = rate * 60 / bpm * BEATS_PER_BAR
    count = max(1, int(np.ceil(len(x) / bar - 0.01)))
    parts = (x[round(i * bar):round((i + 1) * bar)] for i in range(count))
    return [_db((p ** 2).mean()) for p in parts if len(p)]


def _by_band(values):
    return {f"{low}-{high}": _round(v) for (low, high), v in zip(BANDS, values)}


def measure(path, bpm=None):
    """Levels, stereo image and spectrum of a file; with bpm also length in beats and RMS per 4/4 bar.

    The peak is the sample peak: the analogue peak between samples can be higher. `clipped_samples` counts
    samples at full scale, so a file normalised to 0 dB has a few without being distorted.
    `stereo_correlation` is 1 for mono content, 0 for unrelated channels, negative when the mono sum loses
    level, and None when it has no meaning (not two channels, or a silent one).
    """
    if bpm is not None:
        _check_bpm(bpm)
    x, rate = _load(path)
    peak, rms, bands = _levels(x, rate)
    correlation = None
    if x.shape[1] == 2:
        centred = x - x.mean(axis=0)
        scale = np.sqrt((centred ** 2).sum(axis=0).prod())
        if scale > 1e-12:
            correlation = centred.prod(axis=1).sum() / scale
    result = {
        "duration_s": _round(len(x) / rate, 4),
        "sample_rate": rate,
        "channels": x.shape[1],
        "peak_db": _round(peak),
        "rms_db": _round(rms),
        "crest_db": _round(peak - rms),
        "clipped_samples": int((np.abs(x) >= FULL_SCALE).sum()),
        "dc_offset": [_round(v, 6) for v in x.mean(axis=0)],
        "stereo_correlation": _round(correlation, 3),
        "bands_db": _by_band(bands),
    }
    if bpm is not None:
        result["beats"] = _round(len(x) / rate * bpm / 60, 3)
        result["rms_per_bar_db"] = [_round(v) for v in _bar_rms(x, rate, bpm)]
    return result


def compare(reference, other, bpm=None):
    """Differences of `other` from `reference` in dB; positive means `other` has more.

    The `matched` values are what remains after bringing `other` to the RMS of `reference`: judge the tone
    by those, because the louder of two files seems better. RMS is not perceived loudness: it follows the
    lows, so more bass alone makes all the other matched bands go down.
    """
    if bpm is not None:
        _check_bpm(bpm)
    a, b = _load(reference), _load(other)
    (peak_a, rms_a, bands_a), (peak_b, rms_b, bands_b) = _levels(*a), _levels(*b)
    if FLOOR_DB in (rms_a, rms_b):
        raise ValueError("Cannot compare with a silent file")
    gain = rms_b - rms_a
    raw = [None if p is None or q is None else q - p for p, q in zip(bands_a, bands_b)]
    result = {
        "reference": {"peak_db": _round(peak_a), "rms_db": _round(rms_a)},
        "other": {"peak_db": _round(peak_b), "rms_db": _round(rms_b)},
        "peak_difference_db": _round(peak_b - peak_a),
        "rms_difference_db": _round(gain),
        "bands_difference_db": _by_band(raw),
        "matched_peak_difference_db": _round(peak_b - peak_a - gain),
        "matched_bands_difference_db": _by_band([None if v is None else v - gain for v in raw]),
    }
    if bpm is not None:
        bars = zip(_bar_rms(*a, bpm), _bar_rms(*b, bpm))
        result["rms_per_bar_difference_db"] = [_round(q - p) for p, q in bars]
    return result


def _onsets(x, rate):
    """Start of each hit in samples: where it reaches 10% of its rise above what was already sounding."""
    level = np.abs(x).max(axis=1)
    block = max(1, round(rate / 1000))  # 1 ms
    peaks = np.pad(level, (0, -len(level) % block)).reshape(-1, block).max(axis=1)
    # Highest level of the last 25 ms: steady on low notes, and it rises at once with a new hit.
    hold, lag, attack, gap = 25, 10, 30, 50
    # What precedes the start is the end of the file, as in a loop: a tail wrapped around is not a hit.
    lead = np.resize(peaks[::-1], hold - 1 + lag)[::-1]
    held = np.lib.stride_tricks.sliding_window_view(np.concatenate([lead, peaks]), hold).max(axis=1)
    now, before = held[lag:], held[:-lag]
    gate = level.max() * 0.01  # ignore what stays 40 dB below the file's peak
    found, free = [], 0
    for i in np.flatnonzero((now > gate) & (now > 2 * before)):
        if i < free:
            continue
        start = max(0, i - lag) * block
        rise = level[start:(i + attack) * block]
        found.append(start + int(np.argmax(rise >= before[i] + 0.1 * (rise.max() - before[i]))))
        free = i + gap
    return np.array(found)


def grid_error(path, bpm, division=4):
    """How far the hits are from the grid, in ms; positive is late. `division` is grid lines per beat.

    `median_ms` keeps the sign and shows a constant shift; `median_abs_ms` and `max_abs_ms` ignore it.
    `onsets` lists each hit as [beat, error in ms], to see which ones are missing or off.

    Limits:
    - Meant for one layer of separate hits. A hit is a jump of the level to at least double (6 dB) within
      10 ms, so in a full mix or over a loud tail the quieter hits are not seen.
    - Hits less than 50 ms apart count as one; those 40 dB below the file's peak are ignored.
    - The time is where the attack becomes audible: silence or a slow attack inside the sample counts as
      late, and swells, pads or textures give meaningless onsets.
    - The error is to the nearest line, so it never exceeds half a step: a hit off by a whole step looks
      right. Check the beats in `onsets`. The file must start exactly on a beat.
    - The file is taken as a loop: a hit at 0 is seen only if it is twice as loud as the end of the file.
    """
    _check_bpm(bpm)
    if division < 1:
        raise ValueError("division must be at least 1")
    x, rate = _load(path)
    at = _onsets(x, rate) / rate
    step = 60 / bpm / division
    error = (at - np.round(at / step) * step) * 1000
    size = np.abs(error)
    return {
        "count": len(at),
        "grid_step_ms": _round(step * 1000),
        "median_ms": _round(np.median(error)) if len(at) else None,
        "median_abs_ms": _round(np.median(size)) if len(at) else None,
        "max_abs_ms": _round(size.max()) if len(at) else None,
        "onsets": [[_round(t * bpm / 60, 3), _round(e)] for t, e in zip(at, error)],
    }


def loop_seam(path):
    """Whether the end of the file joins its start without a click.

    `jump` is the step from the last sample to the first (full scale = 1), `typical_jump` the RMS step
    between neighbouring samples in the 10 ms before or after the seam, whichever is larger. It is a click
    when the jump is over 4 times the typical one and above -60 dB. Of several channels the worst is given.
    It does not notice a tail cut off where the wave crosses zero, nor a loop of the wrong length.
    """
    x, rate = _load(path)
    near = max(2, round(rate * 0.01))
    if len(x) < 2 * near:
        raise ValueError("The file is too short to be a loop")
    jump = np.abs(x[0] - x[-1])
    sides = [np.sqrt((np.diff(part, axis=0) ** 2).mean(axis=0)) for part in (x[-near:], x[:near])]
    typical = np.maximum(*sides)
    click = (jump > 4 * typical) & (jump > 0.001)
    worst = int(np.argmax(jump / np.maximum(typical, 1e-6)))
    if click.any() and not click[worst]:
        worst = int(np.argmax(click))
    return {
        "clean": not click.any(),
        "jump": _round(jump[worst], 6),
        "jump_db": _round(_db(jump[worst] ** 2)),
        "typical_jump": _round(typical[worst], 6),
        "ratio": _round(jump[worst] / typical[worst]) if typical[worst] else None,
    }
