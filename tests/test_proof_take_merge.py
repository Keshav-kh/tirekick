from _fixtures import challenge

from tirekick.models import LightName
from tirekick.verify.proof_take import LightOut, TakeObservation, merge_observations


def obs(ce_key_on, code="K7Q2XM", vin="1HGCM82633A004352", cont=True):
    return TakeObservation(code_read=code, continuous_take=cont, windshield_vin_read=vin,
                           lights=[LightOut(light=LightName.CHECK_ENGINE, lit_at_key_on=ce_key_on,
                                            on_after_start=False, confidence=0.8)], odometer_read=84000)


def light(a, name=LightName.CHECK_ENGINE):
    return next(l for l in a.lights if l.light == name)


def test_majority_vote_and_agreement():
    a = merge_observations([obs(False), obs(False), obs(True)], "x.mp4", challenge())
    assert light(a).lit_at_key_on is False and a.runs == 3 and a.agreement < 1.0


def test_tie_becomes_unknown():
    a = merge_observations([obs(False), obs(True), obs(None)], "x.mp4", challenge())
    assert light(a).lit_at_key_on is None


def test_code_and_vin_preference():
    a = merge_observations([obs(True, code="K7Q2XN"), obs(True, code="K7Q2XM"), obs(True, vin="1HGCM82643A004352")],
                           "x.mp4", challenge())
    assert a.code_matches and a.windshield_vin_read == "1HGCM82633A004352"


def test_code_needs_most_runs():
    a = merge_observations([obs(True), obs(True, code=None), obs(True, code=None)], "x.mp4", challenge())
    assert not a.code_matches and a.code_read is None
    assert not merge_observations([obs(True)], "x.mp4", challenge(), runs=3).code_matches  # two runs failed
    a = merge_observations([obs(True, code="k7q-2xm"), obs(True), obs(True, code=None)], "x.mp4", challenge())
    assert a.code_matches


def test_cut_is_certain_with_most_runs_or_one_run_plus_ffmpeg():
    cut, clean = obs(True, cont=False), obs(True)
    assert merge_observations([cut, cut, clean], "x.mp4", challenge()).continuous_take is False
    a = merge_observations([cut, clean, clean], "x.mp4", challenge(), probe_cuts=[5.03])
    assert a.continuous_take is False and a.cut_timestamps_s == [5.03]


def test_one_weak_cut_signal_is_only_a_suspicion():
    cut, clean = obs(True, cont=False), obs(True)
    for a in (merge_observations([cut, clean, clean], "x.mp4", challenge()),
              merge_observations([clean, clean, clean], "x.mp4", challenge(), probe_cuts=[5.03])):
        assert a.continuous_take and a.cut_suspected
    a = merge_observations([clean, clean, clean], "x.mp4", challenge())
    assert a.continuous_take and not a.cut_suspected


def test_model_and_ffmpeg_times_for_the_same_cut_are_listed_once():
    seen = [obs(True, cont=False).model_copy(update={"cut_timestamps_s": t}) for t in ([5.0], [5.2, 12.0], [5.0])]
    assert merge_observations(seen, "x.mp4", challenge(), probe_cuts=[5.03]).cut_timestamps_s == [5.03, 12.0]
