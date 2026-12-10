"""Apify Pay-Per-Event (PPE) billing helper."""

from __future__ import annotations

import logging
import math
from collections.abc import Awaitable, Callable
from typing import Any

from .models import EXTRA_PAGES_STEP, FREE_PAGES_INCLUDED

logger = logging.getLogger(__name__)

ChargeCallable = Callable[..., Awaitable[Any]]


def calculate_extra_pages_units(pages: int) -> int:
    """Return number of extra-pages billing units (every 20 pages beyond the first 20)."""
    if pages <= FREE_PAGES_INCLUDED:
        return 0
    return math.ceil((pages - FREE_PAGES_INCLUDED) / EXTRA_PAGES_STEP)


class BillingManager:
    """Wraps Apify Actor.charge() with dual-tier PPE rules and scanned-PDF free fallback."""

    def __init__(self, charge_fn: ChargeCallable | None = None, *, enable_custom_start_event: bool = False) -> None:
        self._charge_fn = charge_fn
        self._enable_custom_start_event = enable_custom_start_event

    async def _charge(self, event_name: str, count: int = 1) -> bool:
        if count <= 0:
            return False
        if self._charge_fn is None:
            return False
        try:
            await self._charge_fn(event_name=event_name, count=count)
            return True
        except Exception as exc:
            # Never crash document parsing if local/dev environment has no PPE pricing configured
            logger.debug("PPE charge skipped for event '%s' (count=%d): %s", event_name, count, exc)
            return False

    async def charge_actor_start(self) -> bool:
        """Safe no-op by default because Apify's built-in `apify-actor-start` charges startup automatically.

        Prevents accidental double-charging when platform startup billing is enabled.
        """
        if not self._enable_custom_start_event:
            return False
        return await self._charge("actor-start", count=1)

    async def charge_for_result(self, result: dict[str, Any]) -> dict[str, int]:
        """Apply PPE billing rules based on parsing outcome.

        Rules:
        - Scanned PDF (`isScannedPdf=True` or `status='warning_scanned_pdf'`): FREE (no document-parsed or extra-pages).
        - Errors or empty files (`status != 'ok'`): FREE.
        - Successfully parsed non-scanned document:
          - `document-parsed`: 1
          - `extra-pages`: ceil((pages - 20) / 20) if pages > 20
        """
        charged: dict[str, int] = {}
        metadata = result.get("metadata") or {}
        status = result.get("status")
        is_scanned = bool(metadata.get("isScannedPdf"))

        if is_scanned or status != "ok":
            return charged

        if await self._charge("document-parsed", count=1):
            charged["document-parsed"] = 1

        pages = int(metadata.get("pages") or 0)
        extra_units = calculate_extra_pages_units(pages)
        if extra_units > 0:
            if await self._charge("extra-pages", count=extra_units):
                charged["extra-pages"] = extra_units

        return charged
