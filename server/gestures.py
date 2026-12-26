"""
Seismic Desk — Asynchronous Multi-Tap Combo Gesture Engine (1x / 2x / 3x)
=========================================================================
Turns individual ML-recognized impacts into rich multi-tap gestures:
  - Single Tap (1x)  -> e.g., Previous / Next Track
  - Double Tap (2x)  -> e.g., Play / Pause or Volume Down
  - Triple Tap (3x)  -> e.g., Lock PC or Show Desktop

Smart Zero-Lag Commit Logic:
  1. Checks which tap counts (1, 2, 3) are actually mapped for the predicted label.
  2. If `max_mapped == 1` (e.g., Coffee Mug only uses 1x): commits IMMEDIATELY (0 ms wait!).
  3. If `2x` or `3x` is mapped:
     - Increments the live combo counter for that label (`1 -> 2 -> 3`) and notifies
       dashboards immediately (`combo_progress` event so UI shows "CENTER • 1/2…").
     - If the count reaches `max_mapped` (e.g., 2 when only 2x is mapped, or 3 when 3x is mapped):
       commits IMMEDIATELY with zero extra delay!
     - Otherwise starts an async timer (`combo_window_ms`, default 580 ms). When the timer
       expires without another tap, commits the final count (`1x`, `2x`, or `3x`)!
     - If `1x` has no action (like Center by default), an accidental single wrist-rest
       expires silently with ZERO action fired!
"""

import asyncio
from collections.abc import Awaitable, Callable
import time
from typing import Any


ComboCallback = Callable[[dict[str, Any]], Awaitable[None]]


class ComboGestureEngine:
    """Tracks multi-tap sequences (1x, 2x, 3x) per class with smart zero-lag commit."""

    def __init__(
        self,
        *,
        combo_window_ms: float = 580.0,
        max_taps: int = 3,
    ) -> None:
        self.combo_window_ms: float = combo_window_ms
        self.max_taps: int = max_taps
        self._pending_label: str | None = None
        self._pending_count: int = 0
        self._pending_meta: dict[str, Any] = {}
        self._timer_task: asyncio.Task[None] | None = None

    def set_window_ms(self, window_ms: float) -> float:
        self.combo_window_ms = float(max(280.0, min(1400.0, window_ms)))
        return self.combo_window_ms

    @property
    def pending_label(self) -> str | None:
        return self._pending_label if self._pending_count > 0 else None

    def cancel_pending(self) -> None:
        if self._timer_task is not None and not self._timer_task.done():
            self._timer_task.cancel()
        self._timer_task = None
        self._pending_label = None
        self._pending_count = 0
        self._pending_meta = {}

    async def register_hit(
        self,
        *,
        label: str,
        zone: str,
        confidence: float,
        max_mapped_taps: int,
        on_commit: ComboCallback,
        is_capturing: Callable[[], bool] | None = None,
        override_window_ms: float | None = None,
    ) -> dict[str, Any]:
        """
        Register one confident, non-ignored impact hit for `label`.

        Returns an immediate status dict for the impact_event:
          - {"state": "committed", "count": k, "combo_key": f"{label}:{k}", ...}
          - {"state": "collecting", "count": k, "max_taps": m, ...}
        """
        clean = label.strip().lower()
        target_max = max(1, min(self.max_taps, max_mapped_taps))

        # If a different label was pending, commit that previous combo first!
        if self._pending_label is not None and self._pending_label != clean:
            prev_payload = self._pop_pending_payload()
            if prev_payload is not None:
                await on_commit(prev_payload)

        # Cancel any running timer while updating count
        if self._timer_task is not None and not self._timer_task.done():
            self._timer_task.cancel()
            self._timer_task = None

        if self._pending_label == clean:
            self._pending_count += 1
        else:
            self._pending_label = clean
            self._pending_count = 1

        self._pending_meta = {
            "label": clean,
            "zone": zone,
            "confidence": round(confidence, 3),
            "max_taps": target_max,
            "ts": int(time.time() * 1000),
        }

        count = self._pending_count

        # Instant commit if we already reached the highest mapped tap count for this label!
        if count >= target_max:
            payload = self._pop_pending_payload()
            assert payload is not None
            await on_commit(payload)
            return {
                "state": "committed",
                "label": clean,
                "count": count,
                "max_taps": target_max,
                "combo_key": f"{clean}:{count}",
                "zone": zone,
                "confidence": round(confidence, 3),
            }

        # Otherwise wait `wait_ms` for a potential 2nd or 3rd tap.
        # Crucially: if DSP is actively mid-capture of the next knock when the timer
        # finishes, wait up to 280 ms for that in-flight knock to finish instead of
        # prematurely splitting a 2x/3x combo!
        wait_ms = float(override_window_ms) if override_window_ms is not None else self.combo_window_ms

        async def _wait_and_commit() -> None:
            try:
                await asyncio.sleep(wait_ms / 1000.0)
                if is_capturing is not None:
                    extra_waited = 0
                    while is_capturing() and extra_waited < 280:
                        await asyncio.sleep(0.02)
                        extra_waited += 20
                payload = self._pop_pending_payload()
                if payload is not None:
                    await on_commit(payload)
            except asyncio.CancelledError:
                pass

        self._timer_task = asyncio.create_task(_wait_and_commit())
        return {
            "state": "collecting",
            "label": clean,
            "count": count,
            "max_taps": target_max,
            "combo_key": f"{clean}:{count}",
            "zone": zone,
            "confidence": round(confidence, 3),
            "window_ms": wait_ms,
        }

    def _pop_pending_payload(self) -> dict[str, Any] | None:
        if self._pending_label is None or self._pending_count <= 0:
            return None
        label = self._pending_label
        count = self._pending_count
        meta = dict(self._pending_meta)
        self._pending_label = None
        self._pending_count = 0
        self._pending_meta = {}
        self._timer_task = None
        return {
            "type": "combo_commit",
            "label": label,
            "count": count,
            "combo_key": f"{label}:{count}",
            "zone": meta.get("zone", "center"),
            "confidence": meta.get("confidence", 1.0),
            "ts": int(time.time() * 1000),
        }
