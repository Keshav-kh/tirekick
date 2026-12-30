"""End-to-end chat flow with fake AI + dry-run WhatsApp (owner: A)."""

import json
import re
import uuid

from tirekick import config, orchestrator, store
from tirekick.models import DealStatus
from tirekick.whatsapp.webhook import IncomingMessage

BUYER, SELLER = "15550000001", "15550000002"
LISTING = "2003 Honda Accord EX, 128k miles, $4,800, runs great, VIN 1HGCM82633A004352. max 5000"


def say(wa_id, text="", media=None):
    orchestrator.handle_message(IncomingMessage(
        wa_id=wa_id, message_id=uuid.uuid4().hex, type="video" if media else "text", text=text,
        mime_type="video/mp4" if media else None, local_media_path=media,
    ))


def outbox():
    path = config.DATA_DIR / "outbox.jsonl"
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def to(wa_id):
    return [m for m in outbox() if m["to"] == wa_id]


def deal_code():
    text = " ".join(m.get("text", {}).get("body", "") for m in to(BUYER))
    return re.search(r"DEAL-\d{4}", text).group(0)


def test_happy_path_ends_agreed_and_seller_only_gets_approved_messages():
    say(BUYER, LISTING)
    code = deal_code()
    say(SELLER, code)
    say(SELLER, media="clips/honest_accord_01.mp4")
    assert len(to(SELLER)) == 2                      # challenge + "got it" only, before any approval
    assert store.get_deal(code).status == DealStatus.NEGOTIATING
    say(BUYER, "1")                                  # approve opening offer
    assert len(to(SELLER)) == 3
    say(SELLER, "I can do 4,600")
    assert len(to(SELLER)) == 3                      # counter draft waits for approval
    say(BUYER, "1")
    say(SELLER, "ok deal")
    say(BUYER, "1")                                  # approve final confirmation
    deal = store.get_deal(code)
    assert deal.status == DealStatus.AGREED
    assert all("EV-" not in m.get("text", {}).get("body", "") for m in to(SELLER))


def test_shady_seller_is_rejected_then_buyer_can_pass():
    say(BUYER, LISTING)
    code = deal_code()
    say(SELLER, code)
    say(SELLER, "send $500 deposit first, I'm out of state")
    say(SELLER, media="clips/shady_accord.mp4")
    deal = store.get_deal(code)
    assert deal.status == DealStatus.REJECTED and deal.report.verdict.value == "red"
    before = len(to(SELLER))
    say(BUYER, "1")                                  # send the polite pass
    assert len(to(SELLER)) == before + 1
    assert store.get_deal(code).status == DealStatus.WALKED_AWAY


def test_duplicate_webhook_delivery_is_ignored():
    msg = IncomingMessage(wa_id=BUYER, message_id="dup-1", type="text", text="hi")
    orchestrator.handle_message(msg)
    orchestrator.handle_message(msg)
    assert len(to(BUYER)) == 1


def test_verification_crash_asks_seller_to_resend(monkeypatch):
    from tirekick import verify

    def boom(deal, path):
        raise RuntimeError("Muse down")

    real = verify.run_verification
    say(BUYER, LISTING)
    code = deal_code()
    say(SELLER, code)
    monkeypatch.setattr(verify, "run_verification", boom)
    say(SELLER, media="clips/honest_accord_01.mp4")
    assert store.get_deal(code).status == DealStatus.CHALLENGE_SENT
    assert "resend" in to(BUYER)[-1]["text"]["body"]
    monkeypatch.setattr(verify, "run_verification", real)
    say(SELLER, media="clips/honest_accord_01.mp4")   # the retry goes through
    assert store.get_deal(code).status == DealStatus.NEGOTIATING


def test_past_seller_can_join_a_new_deal_and_reset_unwedges():
    say(BUYER, LISTING)
    first = deal_code()
    say(SELLER, first)
    say(BUYER, "reset")
    assert store.get_deal(first).status == DealStatus.EXPIRED
    say(BUYER, LISTING)
    second = re.findall(r"DEAL-\d{4}", " ".join(m.get("text", {}).get("body", "") for m in to(BUYER)))[-1]
    assert second != first
    say(SELLER, second)
    assert store.get_deal(second).seller_wa_id == SELLER
    assert store.get_deal(second).status == DealStatus.CHALLENGE_SENT


def test_stale_deal_expires():
    from datetime import timedelta

    say(BUYER, LISTING)
    deal = store.get_deal(deal_code())
    deal.updated_at -= timedelta(hours=25)
    store._path(deal.deal_id).write_text(deal.model_dump_json(), encoding="utf-8")  # bypass save's timestamp
    assert store.find_active_deal_by_buyer(BUYER) is None


def test_messages_during_verification_are_not_blocked_or_clobbered(monkeypatch):
    from tirekick import verify

    real = verify.run_verification

    def slow(deal, path):  # a buyer message lands mid-verification; would deadlock if the lock were held
        say(BUYER, "reset")
        return real(deal, path)

    say(BUYER, LISTING)
    code = deal_code()
    say(SELLER, code)
    monkeypatch.setattr(verify, "run_verification", slow)
    say(SELLER, media="clips/honest_accord_01.mp4")
    deal = store.get_deal(code)
    assert deal.status == DealStatus.EXPIRED and deal.report is None   # stale result dropped, reset kept


def test_join_code_only_works_once_listing_is_ready():
    say(BUYER, "hi")                                  # deal exists but is still NEW
    code = deal_code() if "DEAL-" in str(to(BUYER)) else store.find_active_deal_by_buyer(BUYER).deal_id
    say(SELLER, code)
    deal = store.get_deal(code)
    assert deal.seller_wa_id is None and deal.status == DealStatus.NEW


def _seller_joined():
    say(BUYER, LISTING)
    code = deal_code()
    say(SELLER, code)
    return code


def _unclear_dashboard(monkeypatch):
    """The honest fake take, except nobody could see the check-engine light at key-on."""
    from tirekick import verify

    real = verify.analyze_proof_take

    def blurry(*args, **kw):
        a = real(*args, **kw)
        for light in a.lights:
            if light.light.value == "check_engine":
                light.lit_at_key_on = None
        return a
    monkeypatch.setattr(verify, "analyze_proof_take", blurry)
    return lambda: monkeypatch.setattr(verify, "analyze_proof_take", real)


def test_unclear_video_is_refilmed_before_negotiating(monkeypatch):
    code = _seller_joined()
    first_challenge = store.get_deal(code).challenge.challenge_id
    clear = _unclear_dashboard(monkeypatch)
    say(SELLER, media="clips/honest_accord_01.mp4")
    deal = store.get_deal(code)
    assert deal.status == DealStatus.CHALLENGE_SENT and deal.pending_draft is None
    ask, challenge = (m["text"]["body"] for m in to(SELLER)[-2:])
    assert "dashboard close up" in ask and deal.challenge.code in challenge
    assert deal.challenge.challenge_id != first_challenge  # a retake needs a new code
    clear()
    say(SELLER, media="clips/honest_accord_01.mp4")
    deal = store.get_deal(code)
    assert deal.status == DealStatus.NEGOTIATING
    assert not any("earlier video" in e.summary for e in deal.report.evidence)  # it was only unclear


def test_what_an_earlier_video_showed_stays_in_the_report(monkeypatch):
    from tirekick import verify

    code = _seller_joined()
    real = verify.analyze_proof_take
    monkeypatch.setattr(verify, "analyze_proof_take", lambda *a, **kw: real(*a, **kw).model_copy(
        update={"continuous_take": False, "cut_timestamps_s": [5.0], "odometer_read": 180000}))
    say(SELLER, media="clips/honest_accord_01.mp4")
    assert "The video has cuts at 5s" in to(BUYER)[-1]["text"]["body"]
    monkeypatch.setattr(verify, "analyze_proof_take", real)
    say(SELLER, media="clips/honest_accord_01.mp4")
    deal = store.get_deal(code)
    earlier = [e for e in deal.report.evidence if e.summary.startswith("In an earlier video:")]
    assert any("cuts at 5s" in e.summary for e in earlier)
    assert all(not e.verified and e.severity.value == "yellow" for e in earlier) and deal.report.verdict.value != "green"
    assert len({e.id for e in deal.report.evidence}) == len(deal.report.evidence)
    assert "earlier video" not in str(to(SELLER)) and "earlier video" not in deal.pending_draft.message_text


def test_refilm_requests_stop_after_two(monkeypatch):
    code = _seller_joined()
    _unclear_dashboard(monkeypatch)
    for _ in range(3):
        say(SELLER, media="clips/honest_accord_01.mp4")
    deal = store.get_deal(code)
    assert deal.refilms_requested == 2 and deal.status == DealStatus.NEGOTIATING
    assert any("couldn't confirm the check-engine" in e.summary for e in deal.report.evidence)


def _takes(monkeypatch, *takes):
    """Send one honest fake take per dict, with that light changed ({"check_engine": {...}}); returns the deal."""
    from tirekick import verify

    code, real = _seller_joined(), verify.analyze_proof_take
    for take in takes:
        def film(*args, **kw):
            a = real(*args, **kw)
            for field in ("duration_s", "windshield_vin_read", "door_vin_read"):
                setattr(a, field, take.get(field, getattr(a, field)))
            for o in a.lights:
                for field, value in take.get(o.light.value, {}).items():
                    setattr(o, field, value)
            return a
        monkeypatch.setattr(verify, "analyze_proof_take", film)
        say(SELLER, media="clips/honest_accord_01.mp4")
    return store.get_deal(code)


def test_a_blurry_retake_does_not_clear_a_dark_light(monkeypatch):
    dark, blurry = {"check_engine": {"lit_at_key_on": False}}, {"check_engine": {"lit_at_key_on": None}}
    deal = _takes(monkeypatch, dark, blurry, blurry)
    assert deal.status == DealStatus.REJECTED and deal.report.verdict.value == "red"


def test_a_retake_that_shows_the_light_working_clears_it(monkeypatch):
    deal = _takes(monkeypatch, {"check_engine": {"lit_at_key_on": False}}, {})
    assert deal.status == DealStatus.NEGOTIATING
    assert any(e.summary.startswith("In an earlier video: The check-engine") for e in deal.report.evidence)


def test_an_airbag_light_cannot_be_hidden_by_ending_every_video_early(monkeypatch):
    short = {"duration_s": 28, "airbag": {"on_after_start": True}}      # the engine starts at 24 s
    assert _takes(monkeypatch, short, short, short).status == DealStatus.REJECTED


def test_an_airbag_light_needs_a_retake_that_shows_it_off(monkeypatch):
    short, unseen = {"duration_s": 28, "airbag": {"on_after_start": True}}, {"airbag": {"on_after_start": None}}
    assert _takes(monkeypatch, short, unseen).status == DealStatus.REJECTED


def test_an_airbag_light_that_never_came_on_does_not_count_as_off(monkeypatch):
    short, unlit = {"duration_s": 28, "airbag": {"on_after_start": True}}, {"airbag": {"lit_at_key_on": None}}
    assert _takes(monkeypatch, short, unlit, unlit).status == DealStatus.REJECTED


def test_an_unreadable_retake_does_not_clear_a_bad_vin(monkeypatch):
    bad, unread = {"windshield_vin_read": "1HGCM82643A004352"}, {"windshield_vin_read": None}
    assert _takes(monkeypatch, bad, unread, unread).status == DealStatus.REJECTED


def test_a_retake_must_show_the_door_vin_that_did_not_match(monkeypatch):
    # one misread door VIN (bad check digit), then a retake that skips the door
    assert _takes(monkeypatch, {"door_vin_read": "1HGCM82643A004352"}, {"door_vin_read": None}).status == DealStatus.REJECTED


def test_a_retake_with_a_readable_matching_vin_clears_a_misread(monkeypatch):
    assert _takes(monkeypatch, {"windshield_vin_read": "1HGCM82643A004352"}, {}).status == DealStatus.NEGOTIATING


def test_an_airbag_light_that_goes_off_in_the_retake_is_fine(monkeypatch):
    assert _takes(monkeypatch, {"duration_s": 28, "airbag": {"on_after_start": True}}, {}).status == DealStatus.NEGOTIATING


def test_expired_code_gets_a_new_challenge_instead_of_a_verification():
    from datetime import timedelta

    code = _seller_joined()
    deal = store.get_deal(code)
    old = deal.challenge.challenge_id
    deal.challenge.expires_at -= timedelta(hours=25)
    store.save_deal(deal)
    say(SELLER, media="clips/honest_accord_01.mp4")
    deal = store.get_deal(code)
    assert deal.status == DealStatus.CHALLENGE_SENT and deal.report is None
    assert deal.challenge.challenge_id != old and deal.challenge.code in to(SELLER)[-1]["text"]["body"]
    say(SELLER, media="clips/honest_accord_01.mp4")
    assert store.get_deal(code).status == DealStatus.NEGOTIATING
