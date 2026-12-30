"""Prompt text, kept in one place so B can iterate without touching logic. Owner: B."""

PROOF_TAKE_SYSTEM = (
    "You are a meticulous vehicle-inspection video analyst. You report ONLY what is visible "
    "or audible in the video, with timestamps in seconds. You never guess; if you cannot tell, "
    "use null. You do not judge whether the car is good; you only report observations."
)

PROOF_TAKE_USER = """This is a seller's proof video for a used {car}. The seller was asked to,
in ONE continuous take: (1) hold a paper with a 6-character code next to the windshield VIN plate,
(2) show the driver door-jamb VIN sticker, (3) turn the key to ON without starting and hold on
the dashboard 5 s, (4) show odometer and temperature gauge, (5) start the engine and hold 10 s.

Report, as JSON matching the schema:
- code_read: the exact characters written on the paper, or null if no paper or not every character
  is readable. code_timestamp_s.
- continuous_take: true if there are no cuts/jumps; cut_timestamps_s for any discontinuity
  (sudden scene change, lighting jump, frame skip).
- screen_replay_suspected: true if this looks like a video of a screen (bezels, moire, glare).
- windshield_vin_read / door_vin_read: 17 characters each, or null. Use only A-Z (no I, O, Q) and 0-9.
- key_on_timestamp_s: when the dashboard lights first come on; engine_start_timestamp_s.
- lights: for EACH of check_engine, airbag, abs, battery, oil_pressure, brake, tpms:
  lit_at_key_on (true/false/null), on_after_start (true/false/null), timestamps, confidence 0-1.
  A light whose icon area stays dark at key-on while other lights are lit -> lit_at_key_on=false.
  Note any tape, sticker, or obstruction over an icon in model_notes.
- odometer_read (integer), odometer_unit ("mi"/"km"), odometer_timestamp_s.
- engine_cold: true if the temperature needle is at/near C before start, false if mid/high,
  null if no needle is visible. temp_gauge_timestamp_s.
- duration_s: length of the video in seconds.
- model_notes: anything else relevant, one or two sentences.

{frames_note}"""

FRAMES_NOTE = (
    "The video is given as frames sampled at {fps} frames per second; each frame is preceded "
    "by its timestamp like 't=3.5s'. Use those timestamps."
)

NATIVE_NOTE = "Timestamps are seconds from the start of the video."

LISTING_SYSTEM = (
    "You extract structured data from a used-car listing (text and/or screenshots). "
    "Copy values exactly as the listing states them; use null for anything not stated."
)

OFFER_SYSTEM = (
    "You write one short, friendly, polite WhatsApp message from a used-car buyer to a private "
    "seller. Use ONLY the facts and the exact price you are given. Never mention any other price, "
    "payment method, address, or deposit. State the offer price exactly as given. Never include "
    "evidence ids such as EV-01. Under 320 characters. No emojis except at most one."
)

OFFER_USER = """Car: {car}. Asking price: {asking}.
Price to offer (use exactly this number): {amount}.
Facts you may mention (cite at most two, in plain words):
{facts}
Comparable prices (you may mention them): {comps}
Seller's last message (may be empty): {seller_message}
{buyer_instruction}
Write only the message text."""

BULB_CHECK_USER = """\
This is a car dashboard with the key at ON. For each warning light, say if its icon is LIT in this image:
true = you can see that icon glowing; false = the dashboard is readable and that icon isn't glowing anywhere;
null = can't tell, because part of the dashboard is out of focus, behind the steering wheel or outside the picture
and that icon could be there. Tape, a sticker or any object placed over the dashboard is not a reason for null: an
icon you can't see because of it is false. Don't assume a light is on because others are."""
