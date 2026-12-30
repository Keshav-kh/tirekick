"""Zoomed bulb check: a light only passes, or fails, on what the close-up shows."""

from pathlib import Path

import pytest

from tirekick.models import LightName, LightObservation, ProofTakeAnalysis
from tirekick.verify import dash_zoom
from tirekick.verify.dash_zoom import BulbCheck, confirm_lights, merge_reads
from tirekick.verify.highlight import Box, sam_model


def take(**kw):
    lights = [LightObservation(light=LightName.CHECK_ENGINE, lit_at_key_on=True, on_after_start=True)]  # the wide shot's guess
    return ProofTakeAnalysis(video_path="x.mp4", lights=lights, **{"key_on_timestamp_s": 10.0, **kw})


@pytest.mark.parametrize("reads,expected", [
    ([True, True, False], True), ([False, False, False], False), ([False, False, True], None),
    ([False, None, False], None), ([True, None, None], None), ([], None),
])
def test_dark_needs_every_still_to_agree(reads, expected):
    assert merge_reads(reads) is expected


def test_the_close_up_overrules_the_wide_shot(monkeypatch):
    times = []

    def read(video, t, work):
        times.append(t)
        return BulbCheck(check_engine=False)
    monkeypatch.setattr(dash_zoom, "_read_still", read)
    light = confirm_lights("x.mp4", take(engine_start_timestamp_s=12.0), Path("."))[0]
    assert light.lit_at_key_on is False
    assert light.on_after_start is True  # a "stays on" warning is never dropped, even if the two reads conflict
    assert len(times) == 3 and all(10.0 < t < 12.0 for t in times)  # before the engine starts and lights go off


def test_stills_are_taken_early_because_the_engine_start_is_a_guess(monkeypatch):
    # On a real Mazda clip the lights came on at 0.6s and went off at 2.0s, but the model put the start at 4.5s.
    times = []
    monkeypatch.setattr(dash_zoom, "_read_still", lambda video, t, work: times.append(t))
    confirm_lights("x.mp4", take(key_on_timestamp_s=0.5, engine_start_timestamp_s=4.5), Path("."))
    assert sum(0.6 < t < 1.9 for t in times) == 2


def test_the_crop_covers_every_part_of_the_dashboard_sam_found():
    # On a real Hyundai clip SAM was surest about the small centre screen; the warning lights were outside it.
    screen, gauge = Box(200, 80, 399, 569, 1000, 1000, 0.91), Box(400, 50, 799, 829, 1000, 1000, 0.63)
    x, y, w, h = dash_zoom.crop_area([screen, gauge])
    assert x < 200 and y < 50 and x + w > 800 and y + h > 830       # both boxes, plus a margin
    assert dash_zoom.crop_area([Box(0, 0, 999, 999, 1000, 1000)]) == (0, 0, 1000, 1000)  # never outside the picture


def test_one_good_still_out_of_three_is_not_enough(monkeypatch):
    reads = iter([BulbCheck(check_engine=True), None, None])
    monkeypatch.setattr(dash_zoom, "_read_still", lambda *a: next(reads))
    assert confirm_lights("x.mp4", take(), Path("."))[0].lit_at_key_on is None


def test_a_light_we_could_not_zoom_in_on_is_unconfirmed(monkeypatch):
    monkeypatch.setattr(dash_zoom, "_read_still", lambda *a: None)
    assert confirm_lights("x.mp4", take(), Path("."))[0].lit_at_key_on is None
    assert confirm_lights("x.mp4", take(key_on_timestamp_s=None), Path("."))[0].lit_at_key_on is None


def test_a_blank_sam_model_setting_uses_the_default(monkeypatch):
    monkeypatch.setenv("SAM_MODEL", "")
    assert sam_model() == "sam-3.1"
