"""Automated tests for dual-tier Apify PPE billing and scanned PDF free fallback."""

from __future__ import annotations

import pytest

from src.billing import BillingManager, calculate_extra_pages_units


def test_extra_pages_calculation() -> None:
    assert calculate_extra_pages_units(1) == 0
    assert calculate_extra_pages_units(20) == 0
    assert calculate_extra_pages_units(21) == 1
    assert calculate_extra_pages_units(40) == 1
    assert calculate_extra_pages_units(41) == 2
    assert calculate_extra_pages_units(65) == 3


@pytest.mark.asyncio
async def test_billing_actor_start_noop_and_normal_document() -> None:
    recorded: list[tuple[str, int]] = []

    async def fake_charge(*, event_name: str, count: int = 1) -> None:
        recorded.append((event_name, count))

    billing = BillingManager(charge_fn=fake_charge)
    # Safe no-op by default so platform built-in `apify-actor-start` is never double-charged
    assert await billing.charge_actor_start() is False

    normal_result = {
        "status": "ok",
        "metadata": {"pages": 45, "isScannedPdf": False},
    }
    charged = await billing.charge_for_result(normal_result)

    assert charged == {"document-parsed": 1, "extra-pages": 2}
    assert recorded == [
        ("document-parsed", 1),
        ("extra-pages", 2),
    ]


@pytest.mark.asyncio
async def test_billing_scanned_pdf_is_free() -> None:
    recorded: list[tuple[str, int]] = []

    async def fake_charge(*, event_name: str, count: int = 1) -> None:
        recorded.append((event_name, count))

    billing = BillingManager(charge_fn=fake_charge)
    scanned_result = {
        "status": "warning_scanned_pdf",
        "metadata": {"pages": 50, "isScannedPdf": True},
    }
    charged = await billing.charge_for_result(scanned_result)

    assert charged == {}
    assert recorded == []


@pytest.mark.asyncio
async def test_billing_error_and_empty_are_free() -> None:
    recorded: list[tuple[str, int]] = []

    async def fake_charge(*, event_name: str, count: int = 1) -> None:
        recorded.append((event_name, count))

    billing = BillingManager(charge_fn=fake_charge)
    assert await billing.charge_for_result({"status": "error", "metadata": {"pages": 0}}) == {}
    assert await billing.charge_for_result({"status": "warning_empty", "metadata": {"pages": 1}}) == {}
    assert recorded == []
