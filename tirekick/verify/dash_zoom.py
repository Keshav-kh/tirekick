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
from tirekick.verify.highlight import segment_boxes
from tirekick.verify.muse import image_part, muse_json, text_part

log = logging.getLogger(__name__)

DASH_PHRASE = "dashboard display"    # SAM finds nothing for "instrument cluster"
MAX_WINDOW_S = 4.0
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


def _read_still(video_path: str, t: float, work: Path) -> BulbCheck | None:
    try:
        still, crop = work / f"dash_{t:.2f}.jpg", work / f"dash_{t:.2f}_zoom.jpg"
        _ffmpeg("-ss", str(t), "-i", video_path, "-frames:v", "1", "-q:v", "2", str(still))
        boxes = segment_boxes(still, DASH_PHRASE)
        if not boxes:
            return None
        b = max(boxes, key=lambda x: x.confidence or 0)
        _ffmpeg("-i", str(still), "-vf", f"crop={b.x2 - b.x1 + 1}:{b.y2 - b.y1 + 1}:{b.x1}:{b.y1},scale=1600:-2",
                "-q:v", "2", str(crop))
        return muse_json([{"role": "user", "content": [text_part(prompts.BULB_CHECK_USER), image_part(crop)]}],
                         BulbCheck, tag="bulb_check")
    except Exception as e:  # noqa: BLE001 - an unread still just means the light stays unconfirmed
        log.warning("bulb check at %.2fs failed: %s", t, e)
        return None


def merge_reads(reads: list[bool | None]) -> bool | None:
    """Lit if most stills show it. Dark only if every still agrees (at least two), because dark means red."""
    if reads.count(True) * 2 > len(reads):
        return True
    return False if len(reads) >= 2 and reads.count(False) == len(reads) else None


def confirm_lights(video_path: str, analysis: ProofTakeAnalysis, work: Path) -> list[LightObservation]:
    """`analysis.lights` with lit_at_key_on replaced by the zoomed reading (None when we couldn't zoom)."""
    start, reads = analysis.key_on_timestamp_s, []
    if start is not None:
        end = analysis.engine_start_timestamp_s
        window = min(end - start, MAX_WINDOW_S) if end is not None and end > start else MAX_WINDOW_S / 2
        with ThreadPoolExecutor(max_workers=len(STILLS_AT)) as pool:
            found = pool.map(lambda f: _read_still(video_path, start + f * window, work), STILLS_AT)
            reads = [r for r in found if r is not None]
    lights = []
    for o in analysis.lights:
        lit = merge_reads([getattr(r, o.light.value) for r in reads])
        # A light that never came on can't have "stayed on" after the start: drop the wide shot's guess.
        after = None if lit is False else o.on_after_start
        lights.append(o.model_copy(update={"lit_at_key_on": lit, "on_after_start": after}))
    return lights
