"""Bulb check on zoomed-in dashboard stills. Owner: B.

In a whole video frame a warning light is only a few pixels wide, and the model guesses: it reported lights
as lit that were dark. Here SAM 3.1 finds the dashboard in full-resolution stills, we crop to it, and Muse
Spark reads each crop on its own.
"""

from __future__ import annotations

import logging
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel

from tirekick.models import LightObservation, ProofTakeAnalysis
from tirekick.verify import prompts
from tirekick.verify.highlight import Box, segment_boxes
from tirekick.verify.muse import image_part, muse_json, text_part

log = logging.getLogger(__name__)

DASH_PHRASE = "dashboard display"    # SAM finds nothing for "instrument cluster"
CROP_MARGIN = 0.15                   # warning lights often sit just outside the gauges
WINDOW_S = 2.0                       # look early: the model's engine-start time can be seconds late
STILLS_AT = (0.3, 0.5, 0.8)          # fractions of the key-on window


class BulbCheck(BaseModel):
    check_engine: bool | None = None
    airbag: bool | None = None
    abs: bool | None = None
    battery: bool | None = None
    oil_pressure: bool | None = None
    brake: bool | None = None
    tpms: bool | None = None


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True, timeout=60)


def crop_area(boxes: list[Box]) -> tuple[int, int, int, int]:
    """(x, y, w, h) around every box plus a margin: SAM often returns each gauge or screen separately."""
    x1, y1 = min(b.x1 for b in boxes), min(b.y1 for b in boxes)
    x2, y2 = max(b.x2 for b in boxes) + 1, max(b.y2 for b in boxes) + 1
    mx, my = int((x2 - x1) * CROP_MARGIN), int((y2 - y1) * CROP_MARGIN)
    x, y = max(0, x1 - mx), max(0, y1 - my)
    return x, y, min(boxes[0].w, x2 + mx) - x, min(boxes[0].h, y2 + my) - y


def _read_still(video_path: str, t: float, work: Path) -> BulbCheck | None:
    try:
        still, crop = work / f"dash_{t:.2f}.jpg", work / f"dash_{t:.2f}_zoom.jpg"
        _ffmpeg("-ss", str(t), "-i", video_path, "-frames:v", "1", "-q:v", "2", str(still))
        boxes = segment_boxes(still, DASH_PHRASE)
        if not boxes:
            return None
        x, y, w, h = crop_area(boxes)
        _ffmpeg("-i", str(still), "-vf", f"crop={w}:{h}:{x}:{y},scale=1600:-2", "-q:v", "2", str(crop))
        return muse_json([{"role": "user", "content": [text_part(prompts.BULB_CHECK_USER), image_part(crop)]}],
                         BulbCheck, tag="bulb_check")
    except Exception as e:  # noqa: BLE001 - an unread still just means the light stays unconfirmed
        log.warning("bulb check at %.2fs failed: %s", t, e)
        return None


def merge_reads(reads: list[bool | None]) -> bool | None:
    """Lit if most stills show it. Dark only if every still agrees, because dark means red. A still we
    couldn't read is a None and counts against both, so one lucky read can't settle it."""
    if reads.count(True) * 2 > len(reads):
        return True
    return False if reads and reads.count(False) == len(reads) else None


def confirm_lights(video_path: str, analysis: ProofTakeAnalysis, work: Path) -> list[LightObservation]:
    """`analysis.lights` with lit_at_key_on replaced by the zoomed reading (None when we couldn't zoom)."""
    start = analysis.key_on_timestamp_s
    reads: list[BulbCheck | None] = []
    if start is not None:
        end = analysis.engine_start_timestamp_s
        window = min(end - start, WINDOW_S) if end is not None and end > start else WINDOW_S
        with ThreadPoolExecutor(max_workers=len(STILLS_AT)) as pool:
            reads = list(pool.map(lambda f: _read_still(video_path, start + f * window, work), STILLS_AT))
    return [o.model_copy(update={"lit_at_key_on": merge_reads([r and getattr(r, o.light.value) for r in reads])})
            for o in analysis.lights]
