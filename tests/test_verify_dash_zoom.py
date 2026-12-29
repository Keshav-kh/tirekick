"""Zoomed bulb check: a light only passes, or fails, on what the close-up shows."""

from pathlib import Path

import pytest

from tirekick.models import LightName, LightObservation, ProofTakeAnalysis
from tirekick.verify import dash_zoom
from tirekick.verify.dash_zoom import BulbCheck, confirm_lights, merge_reads
from tirekick.verify.highlight import sam_model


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
