"""Tests for remaining uncovered branches in client, helpers, models, prompts,
service (parallel-fetch edge cases) and tools (error paths)."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from pydantic import ValidationError

from aareguru_mcp import helpers, prompts, tools
from aareguru_mcp.client import AareguruClient, CacheEntry
from aareguru_mcp.config import Settings
from aareguru_mcp.models import (
    AareCurrentData,
    CityListItem,
    CurrentResponse,
    TodayResponse,
)
from aareguru_mcp.service import AareguruService

# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


def _client(handler: Any, **settings: Any) -> AareguruClient:
    """AareguruClient wired to a fake transport with rate limiting disabled."""
    client = AareguruClient(
        settings=Settings(min_request_interval_seconds=0, **settings)
    )
    client.http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client


class TestCacheEntryText:
    def test_str_valid_and_expired(self) -> None:
        entry = CacheEntry("x", ttl_seconds=60)
        assert "valid" in str(entry)
        entry.expires_at = datetime.now() - timedelta(seconds=1)
        assert "expired" in str(entry)

    def test_repr_names_data_type(self) -> None:
        assert "data=dict" in repr(CacheEntry({"a": 1}, ttl_seconds=60))


class TestClientText:
    def test_str_reports_cache_size(self) -> None:
        client = AareguruClient()
        client._set_cache("k", {"v": 1})
        assert "cache_entries=1" in str(client)

    def test_repr_contains_configuration(self) -> None:
        text = repr(AareguruClient())
        assert "base_url=" in text
        assert "cache_ttl=" in text

    def test_to_dict_contains_configuration(self) -> None:
        data = AareguruClient().to_dict()
        assert {"base_url", "app_name", "app_version", "cache_ttl_seconds"} <= set(data)


class TestClientCache:
    def test_expired_entry_is_evicted(self) -> None:
        client = AareguruClient()
        client._set_cache("k", {"v": 1})
        client._cache["k"].expires_at = datetime.now() - timedelta(seconds=1)
        assert client._get_cached("k") is None
        assert "k" not in client._cache

    async def test_second_request_is_served_from_cache(self) -> None:
        calls: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(200, json={"ok": True})

        client = _client(handler)
        assert await client._request("/v2018/x") == {"ok": True}
        assert await client._request("/v2018/x") == {"ok": True}
        assert len(calls) == 1


class TestClientRateLimit:
    async def test_sleeps_for_remaining_interval(self) -> None:
        client = AareguruClient(settings=Settings(min_request_interval_seconds=5))
        client._last_request_time = datetime.now()
        with patch("aareguru_mcp.client.asyncio.sleep", AsyncMock()) as mock_sleep:
            await client._rate_limit()
        mock_sleep.assert_awaited_once()
        assert 0 < mock_sleep.await_args.args[0] <= 5

    async def test_no_sleep_when_interval_elapsed(self) -> None:
        client = AareguruClient(settings=Settings(min_request_interval_seconds=5))
        client._last_request_time = datetime.now() - timedelta(seconds=10)
        with patch("aareguru_mcp.client.asyncio.sleep", AsyncMock()) as mock_sleep:
            await client._rate_limit()
        mock_sleep.assert_not_called()


class TestClientErrors:
    async def test_http_status_error_propagates(self) -> None:
        client = _client(lambda r: httpx.Response(500))
        with pytest.raises(httpx.HTTPStatusError):
            await client._request("/v2018/x", use_cache=False)

    async def test_network_error_propagates(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no route", request=request)

        client = _client(handler)
        with pytest.raises(httpx.RequestError):
            await client._request("/v2018/x", use_cache=False)

    async def test_invalid_cities_payload_raises_validation_error(self) -> None:
        client = _client(lambda r: httpx.Response(200, json=[{"unexpected": 1}]))
        with pytest.raises(ValidationError):
            await client.get_cities()

    async def test_invalid_today_payload_raises_validation_error(self) -> None:
        client = _client(lambda r: httpx.Response(200, json={"aare": "warm"}))
        with pytest.raises(ValidationError):
            await client.get_today("Bern")

    async def test_invalid_current_payload_raises_validation_error(self) -> None:
        client = _client(lambda r: httpx.Response(200, json={"aare": "warm"}))
        with pytest.raises(ValidationError):
            await client.get_current("Bern")

    async def test_history_rejects_start_not_before_end(self) -> None:
        calls: list[httpx.Request] = []
        client = _client(lambda r: calls.append(r) or httpx.Response(200, json={}))
        with pytest.raises(ValueError, match="must be before end"):
            await client.get_history("Bern", "200", "100")
        assert calls == []


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class TestWarmerSuggestion:
    async def test_api_failure_is_swallowed(self) -> None:
        with patch(
            "aareguru_mcp.helpers.AareguruClient", side_effect=RuntimeError("down")
        ):
            assert await helpers.get_warmer_suggestion("Bern", 12.0) is None

    @staticmethod
    def _client_with_cities(cities: list[Any]) -> AsyncMock:
        client = AsyncMock()
        client.get_cities = AsyncMock(return_value=cities)
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=None)
        return client

    async def test_suggests_noticeably_warmer_city(self) -> None:
        cities = [
            SimpleNamespace(city="bern", name="Bern", aare=12.0),
            SimpleNamespace(city="thun", name="Thun", aare=14.5),
            SimpleNamespace(city="brienz", name="Brienz", aare=16.2),
            SimpleNamespace(city="olten", name="Olten", aare=None),
        ]
        client = self._client_with_cities(cities)
        with patch("aareguru_mcp.helpers.AareguruClient", return_value=client):
            tip = await helpers.get_warmer_suggestion("bern", 12.0)
        assert tip == "💡 Tip: Brienz is warmer right now (16.2°C)"

    async def test_no_tip_when_difference_is_one_degree_or_less(self) -> None:
        cities = [
            SimpleNamespace(city="bern", name="Bern", aare=12.0),
            SimpleNamespace(city="thun", name="Thun", aare=13.0),
        ]
        client = self._client_with_cities(cities)
        with patch("aareguru_mcp.helpers.AareguruClient", return_value=client):
            assert await helpers.get_warmer_suggestion("bern", 12.0) is None

    async def test_no_tip_when_no_other_city_has_a_reading(self) -> None:
        cities = [
            SimpleNamespace(city="bern", name="Bern", aare=12.0),
            SimpleNamespace(city="thun", name="Thun", aare=None),
        ]
        client = self._client_with_cities(cities)
        with patch("aareguru_mcp.helpers.AareguruClient", return_value=client):
            assert await helpers.get_warmer_suggestion("bern", 12.0) is None

    async def test_warm_enough_skips_lookup(self) -> None:
        with patch("aareguru_mcp.helpers.AareguruClient") as MockClient:
            assert await helpers.get_warmer_suggestion("Bern", 19.0) is None
        MockClient.assert_not_called()


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class TestModelText:
    def test_aare_current_data_with_values(self) -> None:
        data = AareCurrentData(
            temperature=17.2, flow=120, location="Bern", temperature_text="chalt"
        )
        text = str(data)
        assert "17.2°C" in text and "120.0 m³/s" in text and "chalt" in text

    def test_aare_current_data_without_values(self) -> None:
        text = str(AareCurrentData())
        assert text.count("N/A") == 2

    def test_current_response_with_data(self) -> None:
        response = CurrentResponse(
            aare=AareCurrentData(temperature=17.2, flow=120, location="Bern")
        )
        assert "Bern" in str(response) and "17.2°C" in str(response)

    def test_current_response_with_data_missing_values(self) -> None:
        response = CurrentResponse(aare=AareCurrentData(location="Bern"))
        assert str(response).count("N/A") == 2

    def test_current_response_without_data(self) -> None:
        assert str(CurrentResponse()) == "CurrentResponse(no data)"

    def test_today_response(self) -> None:
        assert "17.2°C" in str(TodayResponse(aare=17.2, name="Bern", text="warm"))
        assert "N/A" in str(TodayResponse(name="Bern"))

    def test_city_list_item(self) -> None:
        item = CityListItem(
            city="bern", name="Bern", longname="Bern, Schönau", aare=17.2
        )
        assert "Bern" in str(item) and "17.2°C" in str(item)
        assert "N/A" in str(CityListItem(city="b", name="B", longname="B"))


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------


class TestPromptVariants:
    async def test_compare_spots_filters(self) -> None:
        text = await prompts.compare_swimming_spots(
            min_temperature=18.5, safety_only=True
        )
        assert "Only include cities with temperature >= 18.5°C" in text
        assert "Only include cities with safe flow levels (< 150 m³/s)" in text

    async def test_compare_spots_without_filters(self) -> None:
        text = await prompts.compare_swimming_spots()
        assert "Only include cities with" not in text

    async def test_shop_browse_with_and_without_search(self) -> None:
        with_search = await prompts.shop_browse("hat")
        assert 'matching "hat"' in with_search
        assert 'search="hat"' in with_search
        assert "matching" not in await prompts.shop_browse()

    async def test_shop_checkout_with_and_without_items(self) -> None:
        assert "The user wants to buy: 2x towel." in await prompts.shop_checkout(
            "2x towel"
        )
        assert "wants to buy" not in await prompts.shop_checkout()


# ---------------------------------------------------------------------------
# Service: parallel-fetch edge cases
# ---------------------------------------------------------------------------


def _fake_gather(items: list[Any]) -> Any:
    async def gather(*coros: Any, return_exceptions: bool = False) -> list[Any]:
        for coro in coros:
            coro.close()  # never awaited; avoid "coroutine was never awaited"
        return items

    return gather


def _mock_client(*city_names: str) -> AsyncMock:
    client = AsyncMock()
    client.get_cities = AsyncMock(
        return_value=[MagicMock(city=name) for name in city_names]
    )
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    return client


class TestCompareCitiesEdgeCases:
    async def test_collects_every_kind_of_failure(self) -> None:
        good = SimpleNamespace(
            aare=SimpleNamespace(
                temperature=18.0, flow=100, temperature_text="warm", location="Bern"
            )
        )
        broken = SimpleNamespace(
            aare=SimpleNamespace(
                temperature=1.0, flow=MagicMock(), temperature_text="x", location="y"
            )
        )
        items = [
            RuntimeError("boom"),
            {"city": "none", "result": None, "error": None},
            {"city": "noaare", "result": SimpleNamespace(aare=None), "error": None},
            {"city": "broken", "result": broken, "error": None},
            {"city": "good", "result": good, "error": None},
        ]
        names = ["none", "noaare", "broken", "good"]
        with (
            patch(
                "aareguru_mcp.service.AareguruClient", return_value=_mock_client(*names)
            ),
            patch("aareguru_mcp.service.asyncio.gather", _fake_gather(items)),
        ):
            result = await AareguruService().compare_cities(names)

        assert [c["city"] for c in result["cities"]] == ["good"]
        by_city = {e["city"]: e["error"] for e in result["errors"]}
        assert by_city["unknown"].startswith("RuntimeError")
        assert by_city["none"] == "No data returned"
        assert by_city["noaare"] == "No aare data available"
        assert "TypeError" in by_city["broken"]


class TestForecastsEdgeCases:
    async def test_unexpected_exception_is_reported_not_raised(self) -> None:
        items = [
            RuntimeError("boom"),
            {"city": "a", "result": {"trend": "stable"}, "error": None},
            {"city": "b", "result": None, "error": "No aare data available"},
        ]
        with (
            patch(
                "aareguru_mcp.service.AareguruClient",
                return_value=_mock_client("a", "b"),
            ),
            patch("aareguru_mcp.service.asyncio.gather", _fake_gather(items)),
        ):
            result = await AareguruService().get_forecasts(["a", "b"])

        assert result["forecasts"] == {"a": {"trend": "stable"}}
        assert result["success_count"] == 1
        assert {e["city"] for e in result["errors"]} == {"unknown", "b"}


# ---------------------------------------------------------------------------
# Tools: shop wrapper error paths
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "method", "args"),
    [
        (tools.get_shop_product, "get_product", (1,)),
        (
            tools.create_checkout_session,
            "create_checkout_session",
            ([{"product_id": 1}],),
        ),
        (
            tools.update_checkout_session,
            "update_checkout_session",
            ("s", {"first_name": "A"}),
        ),
        (tools.complete_checkout, "complete_checkout", ("s",)),
        (tools.cancel_checkout_session, "cancel_checkout_session", ("s",)),
    ],
)
class TestShopToolWrappers:
    async def test_success_returns_service_result(
        self, tool: Any, method: str, args: tuple[Any, ...]
    ) -> None:
        with patch("aareguru_mcp.tools.ShopService") as MockService:
            setattr(MockService.return_value, method, AsyncMock(return_value={"ok": 1}))
            assert await tool(*args) == {"ok": 1}

    async def test_service_exception_becomes_error_dict(
        self, tool: Any, method: str, args: tuple[Any, ...]
    ) -> None:
        with patch("aareguru_mcp.tools.ShopService") as MockService:
            setattr(
                MockService.return_value,
                method,
                AsyncMock(side_effect=RuntimeError("down")),
            )
            assert await tool(*args) == {"error": "down"}
