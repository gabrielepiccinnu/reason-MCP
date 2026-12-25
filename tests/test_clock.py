import random

from reason_mcp.clock import SongClock
from reason_mcp.server import _run_up


def play(clock, seconds_per_beat, beats, start=0.0, loop=None, delay=(0.009, 0.059)):
    """Reports every 50 ms from time 100 on; loop = (start, end) in beats."""
    rnd = random.Random(1)
    for i in range(int(beats * seconds_per_beat / 0.05)):
        beat = start + i * 0.05 / seconds_per_beat
        if loop and beat >= loop[1]:
            beat -= loop[1] - loop[0]
        clock.report(beat, 100 + i * 0.05 + rnd.uniform(*delay))


def test_measures_a_slow_audio_clock_despite_report_jitter():
    clock = SongClock(60 / 134)
    play(clock, 60 / 125, 64)
    assert clock.reliable
    assert abs(clock.ratio - 125 / 134) < 0.002


def test_nominal_tempo_until_enough_playback():
    clock = SongClock(0.5)
    play(clock, 0.6, 2)
    assert not clock.reliable and clock.seconds_per_beat == 0.5 and clock.time_of(4) is None


def test_time_of_is_when_reason_gets_there():
    for bpm in (125, 134):
        clock = SongClock(60 / 134, origin=8)
        play(clock, 60 / bpm, 16, start=8)
        assert abs(clock.time_of(16) - (100 + 16 * 60 / bpm)) < 0.02


def test_time_of_across_a_loop():
    """Run up through beats 64..80 of a loop from 0 to 80, then go on from its start."""
    clock = SongClock(60 / 134, origin=64, loop_beats=80)
    play(clock, 60 / 134, 40, start=64, loop=(0, 80))
    assert abs(clock.time_of(40) - (100 + 40 * 60 / 134)) < 0.01


def test_a_jump_without_loop_restarts_the_measurement():
    clock = SongClock(0.5)
    play(clock, 0.5, 8, start=20)
    clock.report(3.0, 200)
    assert not clock.reliable


def test_run_up_uses_a_loop_only_near_the_song_start():
    assert _run_up(9, 64) == (5, None)
    assert _run_up(1, 64) == (17, (1, 21))
    assert _run_up(2, 3) == (3, (2, 7))
