"""Tests for app refresh tools, skeleton loaders, the debug app and render branches."""

import json
import runpy
import sys
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from prefab_ui.app import PrefabApp
from prefab_ui.components import Column

from aareguru_mcp.apps import _skeletons
from aareguru_mcp.apps.city_finder import refresh_cities
from aareguru_mcp.apps.compare import fetch_comparison
from aareguru_mcp.apps.conditions import refresh_conditions
from aareguru_mcp.apps.conditions_debug import conditions_debug_all
from aareguru_mcp.apps.conditions_flow import refresh_flow
from aareguru_mcp.apps.conditions_sun import refresh_sun, sun_card
from aareguru_mcp.apps.conditions_temperature import (
    refresh_temperature,
    temperature_card,
)
from aareguru_mcp.apps.conditions_weather import refresh_weather, weather_card
from aareguru_mcp.apps.forecast import forecast_view, refresh_forecast
from aareguru_mcp.apps.history import fetch_history
from aareguru_mcp.apps.intraday import intraday_view, refresh_intraday
from aareguru_mcp.apps.map import refresh_map
from aareguru_mcp.apps.safety import refresh_safety
from aareguru_mcp.apps.shop import refresh_shop_cart
from aareguru_mcp.apps.shop_catalog import refresh_shop_catalog


def _json(result: PrefabApp) -> str:
    return json.dumps(result.to_json(), ensure_ascii=False)


def _patch_service(data: dict[str, Any]) -> Any:
    """Patch AareguruService (as imported by the apps) to return `data`."""
    patcher = patch("aareguru_mcp.apps.AareguruService")
    mock = patcher.start()
    mock.return_value.get_current_conditions = AsyncMock(return_value=data)
    return patcher


# ---------------------------------------------------------------------------
# refresh_* tools called from the UI
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tool",
    [
        refresh_conditions,
        refresh_flow,
        refresh_temperature,
        refresh_safety,
        refresh_forecast,
        refresh_intraday,
        refresh_sun,
        refresh_weather,
    ],
)
async def test_city_refresh_tools_fetch_current_conditions(tool: Any) -> None:
    with patch("aareguru_mcp.apps.AareguruService") as MockService:
        MockService.return_value.get_current_conditions = AsyncMock(
            return_value={"fresh": True}
        )
        result = await tool("Thun")
    assert result == {"fresh": True}
    MockService.return_value.get_current_conditions.assert_awaited_once_with("Thun")


@pytest.mark.parametrize("tool", [refresh_cities, fetch_comparison])
async def test_comparison_refresh_tools(tool: Any) -> None:
    with patch("aareguru_mcp.apps.AareguruService") as MockService:
        MockService.return_value.compare_cities = AsyncMock(return_value={"rank": []})
        result = await tool(["Bern", "Thun"])
    assert result == {"rank": []}
    MockService.return_value.compare_cities.assert_awaited_once_with(["Bern", "Thun"])


async def test_fetch_history_delegates() -> None:
    with patch("aareguru_mcp.apps.AareguruService") as MockService:
        MockService.return_value.get_historical_data = AsyncMock(
            return_value={"timeseries": []}
        )
        result = await fetch_history("Bern", "-7 days", "now")
    assert result == {"timeseries": []}
    MockService.return_value.get_historical_data.assert_awaited_once_with(
        "Bern", "-7 days", "now"
    )


async def test_refresh_map_combines_cities_and_comparison() -> None:
    with patch("aareguru_mcp.apps.AareguruService") as MockService:
        svc = MockService.return_value
        svc.get_cities_list = AsyncMock(return_value=[{"city": "Bern"}])
        svc.compare_cities = AsyncMock(return_value={"rank": ["Bern"]})
        result = await refresh_map("Bern")
    assert result == {
        "cities": [{"city": "Bern"}],
        "compare": {"rank": ["Bern"]},
        "focus": "Bern",
    }
    svc.compare_cities.assert_awaited_once_with(None)


async def test_refresh_shop_cart_delegates() -> None:
    with patch("aareguru_mcp.shop_service.ShopService") as MockService:
        MockService.return_value.get_session = AsyncMock(return_value={"status": "x"})
        assert await refresh_shop_cart("s1") == {"status": "x"}
    MockService.return_value.get_session.assert_awaited_once_with("s1")


async def test_refresh_shop_catalog_passes_search() -> None:
    with patch("aareguru_mcp.shop_service.ShopService") as MockService:
        MockService.return_value.list_products = AsyncMock(return_value={"count": 0})
        assert await refresh_shop_catalog("hat") == {"count": 0}
    MockService.return_value.list_products.assert_awaited_once_with("hat")


# ---------------------------------------------------------------------------
# Skeleton loaders
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", _skeletons.__all__)
def test_skeleton_renders_inside_a_column(name: str) -> None:
    with Column() as view:
        getattr(_skeletons, name)()
    assert view.to_json()["children"]


# ---------------------------------------------------------------------------
# Debug app
# ---------------------------------------------------------------------------

_FULL_DATA: dict[str, Any] = {
    "aare": {
        "location": "Bern",
        "location_long": "Bern, Schönau",
        "temperature": 17.2,
        "forecast2h": 17.9,
        "temperature_text": "geil aber chli chalt",
        "flow": 120,
    },
    "weather": {
        "current": {"tt": 18.5},
        "today": {"n": {"symt": 1, "syt": "sonnig", "rrisk": 20, "rr": 1.2}},
        "forecast": [{"tn": 10, "tx": 22, "symt": 2, "dayshort": "Mo"}],
    },
    "sun": {
        "today": {"suntotal": "8h 20m", "sunrelative": 62.0},
        "sunlocations": [{"name": "Bern", "sunsetlocal": "18:30", "timeleft": 7260}],
    },
}


class TestConditionsDebug:
    async def test_renders_all_sections_with_location(self) -> None:
        patcher = _patch_service(_FULL_DATA)
        try:
            result = await conditions_debug_all("Bern")
        finally:
            patcher.stop()
        rendered = _json(result)
        assert "Debug: All Condition Apps — Bern, Schönau" in rendered
        for heading in (
            "Temperature App",
            "Flow & Safety App",
            "Weather App",
            "Sun App",
        ):
            assert heading in rendered
        assert result.state["city"] == "Bern"
        assert result.state["all_data"] == _FULL_DATA

    async def test_empty_data_falls_back_to_skeletons_and_city_name(self) -> None:
        patcher = _patch_service({})
        try:
            result = await conditions_debug_all("Thun")
        finally:
            patcher.stop()
        assert "Debug: All Condition Apps — Thun" in _json(result)

    async def test_location_falls_back_to_short_name(self) -> None:
        patcher = _patch_service({"aare": {"location": "Olten"}})
        try:
            result = await conditions_debug_all("x")
        finally:
            patcher.stop()
        assert "— Olten" in _json(result)


# ---------------------------------------------------------------------------
# Weather and sun sections
# ---------------------------------------------------------------------------


class TestWeatherCard:
    async def test_renders_current_period_and_forecast_strip(self) -> None:
        patcher = _patch_service(_FULL_DATA)
        try:
            result = await weather_card("Bern", "en")
        finally:
            patcher.stop()
        rendered = _json(result)
        assert "sonnig" in rendered
        assert "1.2 mm" in rendered
        assert "Mo" in rendered
        assert "Bern, Schönau" in rendered

    async def test_period_without_description_or_rain(self) -> None:
        data = {
            "weather": {
                "current": {"tt": 5},
                "today": {"v": {"symt": 3, "rrisk": 0, "rr": 0}},
                "forecast": [{"tx": 9}, {"tn": 1, "symt": None}],
            }
        }
        patcher = _patch_service(data)
        try:
            result = await weather_card("Bern", "en")
        finally:
            patcher.stop()
        rendered = _json(result)
        assert " mm" not in rendered
        assert "—" in rendered  # missing dayshort placeholder

    async def test_missing_weather_shows_skeleton(self) -> None:
        patcher = _patch_service({"aare": {"location": "Bern"}})
        try:
            result = await weather_card("Bern", "en")
        finally:
            patcher.stop()
        assert isinstance(result, PrefabApp)
        assert result.state["weather"] is None


class TestSunCard:
    async def test_location_badges_with_timeleft(self) -> None:
        data = {
            "sun": {
                "today": {"suntotal": "8h 20m", "sunrelative": 62.0},
                "sunlocations": [
                    {"name": "Bern", "sunsetlocal": "18:30", "timeleft": 7260},
                    {"name": "Thun", "timeleftstring": "1h 5m"},
                    {"name": None},
                ],
            }
        }
        patcher = _patch_service(data)
        try:
            result = await sun_card("Bern", "en")
        finally:
            patcher.stop()
        rendered = _json(result)
        assert "☀ Bern · 2h 1m" in rendered
        assert "☀ Thun · 1h 5m" in rendered
        assert "☀ —" in rendered
        assert "18:30" in rendered

    async def test_missing_sun_shows_skeleton(self) -> None:
        patcher = _patch_service({})
        try:
            result = await sun_card("Bern", "en")
        finally:
            patcher.stop()
        assert result.state["sun"] is None


# ---------------------------------------------------------------------------
# Temperature trend + forecast view + intraday
# ---------------------------------------------------------------------------


class TestTemperatureTrend:
    @pytest.mark.parametrize(
        ("forecast", "expected"),
        [(18.0, "↑ 18.0° in 2h"), (16.0, "↓ 16.0° in 2h"), (17.1, "→ 17.1° in 2h")],
    )
    async def test_trend_text(self, forecast: float, expected: str) -> None:
        patcher = _patch_service(
            {"aare": {"location": "Bern", "temperature": 17.0, "forecast2h": forecast}}
        )
        try:
            result = await temperature_card("Bern", "en")
        finally:
            patcher.stop()
        assert expected in _json(result)


class TestForecastView:
    @pytest.mark.parametrize(
        ("forecast", "arrow"), [(18.0, "↑"), (16.0, "↓"), (17.05, "→")]
    )
    async def test_trend_arrow(self, forecast: float, arrow: str) -> None:
        patcher = _patch_service(
            {"aare": {"location": "Bern", "temperature": 17.0, "forecast2h": forecast}}
        )
        try:
            result = await forecast_view("Bern", "en")
        finally:
            patcher.stop()
        assert arrow in _json(result)

    async def test_warning_alert_is_rendered(self) -> None:
        patcher = _patch_service(
            {"aare": {"location": "Bern", "flow": 350, "warning": "Hochwasser!"}}
        )
        try:
            result = await forecast_view("Bern", "en")
        finally:
            patcher.stop()
        assert "Hochwasser!" in _json(result)

    async def test_time_labels_for_int_str_and_missing_times(self) -> None:
        data = {
            "aare": {"location": "Bern"},
            "forecast": [
                {"time": 1_700_000_000, "tt": 10, "rr": 0.5},
                {"time": "2026-11-27T14:00:00Z", "temperature": 12},
                {"time": "short", "tt": 8},
                {"tt": 7},
                {"time": 1_700_003_600},  # no air temp: dropped from chart
            ],
        }
        patcher = _patch_service(data)
        try:
            result = await forecast_view("Bern", "en")
        finally:
            patcher.stop()
        rendered = _json(result)
        assert "14:00" in rendered
        assert isinstance(result, PrefabApp)


class TestIntradayView:
    async def test_label_formats_and_skipped_points(self) -> None:
        data = {
            "aare": {"location": "Bern", "temperature": 17.0},
            "aarepast": [
                {"time": 1_700_000_000, "aare": 16.4},
                {"time": "2026-11-27T09:30:00Z", "temperature": 16.8},
                {"time": "odd", "aare": 17.0},
                {"time": 1_700_007_200, "aare": None},  # skipped
            ],
        }
        patcher = _patch_service(data)
        try:
            result = await intraday_view("Bern", "en")
        finally:
            patcher.stop()
        rendered = _json(result)
        assert "09:30" in rendered
        assert "odd" in rendered
        assert "16.4" in rendered


# ---------------------------------------------------------------------------
# python -m aareguru_mcp
# ---------------------------------------------------------------------------


def test_module_main_runs_entry_point(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(sys.modules, "aareguru_mcp.__main__", raising=False)
    with patch("aareguru_mcp.server.entry_point") as mock_entry:
        runpy.run_module("aareguru_mcp", run_name="__main__")
    mock_entry.assert_called_once_with()
