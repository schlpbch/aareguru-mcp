"""Regression tests for the visual-polish pass over the Prefab apps."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from prefab_ui.app import PrefabApp

from aareguru_mcp.apps._constants import _DK, _FONT_CSS
from aareguru_mcp.apps._helpers import _fmt_axis_time
from aareguru_mcp.apps.city_finder import city_finder_view
from aareguru_mcp.apps.compare import compare_cities_table
from aareguru_mcp.apps.conditions import conditions_dashboard
from aareguru_mcp.apps.conditions_flow import flow_card
from aareguru_mcp.apps.conditions_sun import sun_card
from aareguru_mcp.apps.conditions_temperature import temperature_card
from aareguru_mcp.apps.conditions_weather import weather_card
from aareguru_mcp.apps.forecast import forecast_view
from aareguru_mcp.apps.history import historical_chart
from aareguru_mcp.apps.intraday import intraday_view
from aareguru_mcp.apps.map import aare_map
from aareguru_mcp.apps.safety import safety_briefing
from aareguru_mcp.apps.shop import shop_cart_view
from aareguru_mcp.apps.shop_catalog import shop_catalog_view
from aareguru_mcp.apps.shop_product import product_view

# ---------------------------------------------------------------------------
# Axis labels
# ---------------------------------------------------------------------------


class TestAxisTimeLabel:
    def test_epoch_seconds(self) -> None:
        ts = 1_700_000_000
        assert _fmt_axis_time(ts) == datetime.fromtimestamp(ts).strftime("%d.%m. %H:%M")

    def test_epoch_as_digit_string(self) -> None:
        ts = 1_700_000_000
        assert _fmt_axis_time(str(ts)) == _fmt_axis_time(ts)

    def test_iso_with_z_suffix(self) -> None:
        assert _fmt_axis_time("2026-11-21T05:00:00Z") == "21.11. 05:00"

    def test_iso_without_date_part(self) -> None:
        assert _fmt_axis_time("2026-11-21T05:30:00Z", with_date=False) == "05:30"

    def test_unparseable_value_is_returned_unchanged(self) -> None:
        assert _fmt_axis_time("not a time") == "not a time"

    def test_out_of_range_epoch_is_returned_unchanged(self) -> None:
        assert _fmt_axis_time(10**20) == str(10**20)


# ---------------------------------------------------------------------------
# Shared CSS is applied via the `css` field (not `stylesheets`, which takes URLs)
# ---------------------------------------------------------------------------


def test_dark_surface_variables_follow_prefers_color_scheme() -> None:
    assert "@media(prefers-color-scheme:dark){html:root{" in _FONT_CSS
    for variable in (
        "--card:",
        "--card-foreground:",
        "--border:",
        "--muted-foreground:",
    ):
        assert variable in _FONT_CSS


def test_dark_sunny_background_is_dark_enough_for_light_text() -> None:
    red, green, blue = (int(_DK.BG_SUNNY[i : i + 2], 16) for i in (1, 3, 5))
    luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
    assert luminance < 100  # the old bright #fde047 sat near 220


@contextmanager
def _patched(conditions: dict[str, Any] | None = None) -> Iterator[tuple[Any, Any]]:
    """Patch both services; yields (AareguruService mock, ShopService mock)."""
    with (
        patch("aareguru_mcp.apps.AareguruService") as aare,
        patch("aareguru_mcp.shop_service.ShopService") as shop,
    ):
        svc = aare.return_value
        svc.get_current_conditions = AsyncMock(return_value=conditions or {})
        svc.compare_cities = AsyncMock(return_value={"cities": []})
        svc.get_cities_list = AsyncMock(return_value=[])
        svc.get_historical_data = AsyncMock(return_value={"timeseries": []})
        shop_svc = shop.return_value
        shop_svc.list_products = AsyncMock(return_value={"products": [], "count": 0})
        shop_svc.get_product = AsyncMock(return_value={})
        shop_svc.get_session = AsyncMock(return_value={"error": "not found"})
        yield aare, shop


@pytest.mark.parametrize(
    "build",
    [
        lambda: temperature_card("Bern", "en"),
        lambda: flow_card("Bern", "en"),
        lambda: weather_card("Bern", "en"),
        lambda: sun_card("Bern", "en"),
        lambda: conditions_dashboard("Bern", "en"),
        lambda: safety_briefing("Bern", "en"),
        lambda: forecast_view("Bern", "en"),
        lambda: intraday_view("Bern", "en"),
        lambda: historical_chart("Bern", "-7 days", "now", "en"),
        lambda: compare_cities_table(None, "en"),
        lambda: city_finder_view("temperature", "en"),
        lambda: aare_map("Bern", "en"),
        lambda: shop_catalog_view("", "en"),
        lambda: product_view(0, "en"),
        lambda: shop_cart_view("", "en"),
    ],
)
async def test_every_app_injects_shared_css_inline(build: Any) -> None:
    with _patched():
        app = await build()
    assert isinstance(app, PrefabApp)
    assert app.css == [_FONT_CSS]
    assert not app.stylesheets  # inline CSS in this field becomes a broken <link>


# ---------------------------------------------------------------------------
# Charts: one scale per quantity
# ---------------------------------------------------------------------------


def _count(app: PrefabApp, chart: str) -> int:
    return json.dumps(app.to_json()).count(f'"type": "{chart}"')


async def _render(build: Any, conditions: dict[str, Any] | None = None) -> PrefabApp:
    with _patched(conditions):
        return await build()


async def test_history_splits_temperature_and_flow_into_separate_charts() -> None:
    series = [
        {
            "time": f"2026-11-2{i // 24}T{i % 24:02d}:00:00Z",
            "aare": 14 + i / 50,
            "flow": 100 + i,
        }
        for i in range(48)
    ]
    with _patched() as (aare, _):
        aare.return_value.get_historical_data = AsyncMock(
            return_value={"timeseries": series}
        )
        app = await historical_chart("Bern", "-2 days", "now", "en")
    rendered = json.dumps(app.to_json(), ensure_ascii=False)
    assert _count(app, "LineChart") == 1
    assert _count(app, "AreaChart") == 1
    assert "20.11. 05:00" in rendered
    assert "T05:00:00Z" not in rendered


async def test_history_without_flow_draws_only_the_temperature_chart() -> None:
    series = [
        {"time": f"2026-11-20T{i:02d}:00:00Z", "aare": 14.0 + i / 10} for i in range(12)
    ]
    with _patched() as (aare, _):
        aare.return_value.get_historical_data = AsyncMock(
            return_value={"timeseries": series}
        )
        app = await historical_chart("Bern", "-1 day", "now", "en")
    assert _count(app, "LineChart") == 1
    assert _count(app, "AreaChart") == 0


async def test_forecast_draws_precipitation_as_bars() -> None:
    data = {
        "aare": {"location": "Bern", "temperature": 17.0},
        "forecast": [
            {"time": 1_700_000_000 + 3600 * i, "tt": 15 + i, "rr": 0.5 * i}
            for i in range(6)
        ],
    }
    app = await _render(lambda: forecast_view("Bern", "en"), data)
    assert _count(app, "LineChart") == 1
    assert _count(app, "BarChart") == 1
    assert _count(app, "AreaChart") == 0


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------


def _descendants(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        found.append(node)
        for value in node.values():
            found.extend(_descendants(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_descendants(item))
    return found


async def test_weather_forecast_strip_is_not_squeezed_into_the_grid() -> None:
    data = {
        "weather": {
            "current": {"tt": 19.4},
            "today": {"n": {"symt": 2, "syt": "sonnig", "rrisk": 20, "rr": 0.4}},
            "forecast": [
                {"dayshort": d, "symt": 2, "tn": 9, "tx": 21} for d in "MDMDFS"
            ],
        }
    }
    app = await _render(lambda: weather_card("Bern", "en"), data)
    grids = [n for n in _descendants(app.to_json()) if n.get("type") == "Grid"]
    assert grids
    for grid in grids:
        assert not any(
            "overflow-x-auto" in str(n.get("cssClass", "")) for n in _descendants(grid)
        )
    assert (
        json.dumps(app.to_json()).count("flex-1") >= 6
    )  # all six days share the width


async def test_cart_address_lines_are_stacked_in_a_column() -> None:
    session = {
        "session_id": "s1",
        "status": "ready_for_complete",
        "total_chf": 39.0,
        "line_items": [],
        "billing": {
            "first_name": "Hans",
            "last_name": "Muster",
            "email": "h@example.ch",
        },
        "order_id": None,
        "continue_url": None,
    }
    with _patched() as (_, shop):
        shop.return_value.get_session = AsyncMock(return_value=session)
        app = await shop_cart_view("s1", "en")
    cards = [
        n
        for n in _descendants(app.to_json())
        if n.get("type") == "Card" and "border-l-[4px]" in str(n.get("cssClass", ""))
    ]
    assert cards
    kinds = [n.get("type") for n in _descendants(cards[0])]
    assert "Column" in kinds
    assert "Hans Muster" in json.dumps(cards[0])


# ---------------------------------------------------------------------------
# Safety briefing contrast
# ---------------------------------------------------------------------------


def _hex_contrast(foreground: str, background: str = "#ffffff") -> float:
    def luminance(color: str) -> float:
        channels = [int(color.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        lin = [
            c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            for c in channels
        ]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    lighter, darker = sorted(
        (luminance(foreground), luminance(background)), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


async def _safety(level: int | None, flow: float) -> str:
    data = {"aare": {"location": "Bern", "flow": flow, "flow_gefahrenstufe": level}}
    app = await _render(lambda: safety_briefing("Bern", "en"), data)
    return json.dumps(app.to_json(), ensure_ascii=False)


async def test_safety_inactive_levels_are_not_faded_with_opacity() -> None:
    rendered = await _safety(2, 142)
    assert "opacity-40" not in rendered
    assert "opacity-" not in rendered


async def test_safety_current_level_is_tinted() -> None:
    rendered = await _safety(3, 250)
    assert "bg-[#b45309]/10" in rendered  # level 3 accent as a light tint


async def test_safety_small_text_meets_wcag_aa_in_light_mode() -> None:
    from aareguru_mcp.apps._constants import _AG_TXT_PRIMARY

    # 10px guidance text is rendered at 80% (descriptions) / 70% (heading)
    for alpha in (0.8, 0.7):
        channels = [int(_AG_TXT_PRIMARY.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
        blended = "#" + "".join(
            f"{round(c * alpha + 255 * (1 - alpha)):02x}" for c in channels
        )
        assert _hex_contrast(blended) >= 4.5, alpha
    rendered = await _safety(2, 142)
    assert "/80" in rendered and "/70" in rendered
    assert "/60" not in rendered and "/50" not in rendered


async def test_safety_level_one_text_uses_accessible_teal() -> None:
    rendered = await _safety(1, 50)
    assert "text-[#007d76]" in rendered
    assert "text-[#00b2aa]" not in rendered  # the pale accent is border-only
    assert _hex_contrast("#007d76") >= 4.5
    assert "border-l-[#00b2aa]" in rendered
