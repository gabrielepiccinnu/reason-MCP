"""Follow Reason's own clock.

Reason's transport runs on the audio device, which can be slower or faster than the computer's
clock (seen live: 125 instead of 134 BPM on Bluetooth headphones), and it starts a variable time
after the Record button is pressed. Notes timed by the computer alone miss Reason's grid.
"""

import time

TICKS_PER_BEAT = 15360  # unit of Remote's "Song Position"


class SongClock:
    """Relates Reason's song position to the computer's clock while Reason plays.

    Positions are in beats. With `loop_beats`, a jump back counts as one turn of a loop of that length;
    without it, a jump back starts the measurement again.
    """

    MIN_BEATS = 2  # length of playback needed for a first estimate
    SURE_BEATS = 32  # up to here a small deviation from the song tempo is taken for report jitter
    JITTER = 0.03
    # Reports are late by a varying time. This much before the promptest one, a note sent lands on the
    # position it reported (measured with recorded notes).
    REPORT_DELAY = 0.009

    def __init__(self, nominal, origin=0.0, loop_beats=None):
        self.nominal = nominal  # seconds per beat the song tempo asks for
        self.origin = origin  # position playback starts from; beats are counted from here
        self.loop_beats = loop_beats
        self._turns = 0
        self._last = None
        self._points = []

    def report(self, position, at):
        if position == self._last:
            return
        if self._last is not None and position < self._last:
            if self.loop_beats:
                self._turns += 1
            else:
                self.origin, self._points = position, []
        self._last = position
        beat = position - self.origin + self._turns * (self.loop_beats or 0)
        if beat >= 1:  # Reason stalls for a moment when it starts
            self._points.append((beat, at))

    @property
    def beats(self):
        return self._points[-1][0] - self._points[0][0] if self._points else 0

    @property
    def reliable(self):
        return self.beats >= self.MIN_BEATS and len(self._points) >= 10

    @property
    def seconds_per_beat(self):
        if not self.reliable:
            return self.nominal
        n = len(self._points)
        mean_b = sum(b for b, _ in self._points) / n
        mean_t = sum(t for _, t in self._points) / n
        slope = sum((b - mean_b) * (t - mean_t) for b, t in self._points) / sum(
            (b - mean_b) ** 2 for b, _ in self._points
        )
        return slope if 0.5 < slope / self.nominal < 2 else self.nominal

    @property
    def ratio(self):
        """Actual speed relative to the song tempo: 1.0 is right, 0.93 is 7 % slow."""
        return self.nominal / self.seconds_per_beat

    def time_of(self, beat):
        """When to send something that must land `beat` beats after the origin; None if not known yet."""
        if not self.reliable:
            return None
        spb = self.seconds_per_beat
        if self.beats < self.SURE_BEATS and abs(spb / self.nominal - 1) < self.JITTER:
            spb = self.nominal
        return min(t - b * spb for b, t in self._points) - self.REPORT_DELAY + beat * spb


def watch(link, key, clock):
    """Feed the clock with the newest report of the song position, item `key`."""
    state = link.get(key)
    if state is not None and state.text.isdigit():
        clock.report(int(state.text) / TICKS_PER_BEAT, link.item_rx.get(key, time.monotonic()))
