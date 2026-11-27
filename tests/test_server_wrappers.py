"""Tests for the thin MCP wrappers and elicitation branches in server.py.

Registered resources/prompts/tools are exercised through FastMCP's in-memory
Client (so registration and delegation are both verified); the elicitation
branches are exercised by calling the tool functions with a mock Context.
"""

import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastmcp import Client
from fastmcp.server.elicitation import AcceptedElicitation, DeclinedElicitation

from aareguru_mcp import server


def _ctx(*responses: Any) -> AsyncMock:
    """Mock Context whose elicit() yields the given responses in order."""
    ctx = AsyncMock()
    ctx.elicit = AsyncMock(side_effect=list(responses))
    return ctx


def _accepted(data: str) -> AcceptedElicitation:
    return AcceptedElicitation(data=data)


# ---------------------------------------------------------------------------
# Registered resources
# ---------------------------------------------------------------------------


class TestResourceWrappers:
    @pytest.mark.parametrize(
        ("uri", "target", "expected_args"),
        [
            ("aareguru://cities", "get_cities", ()),
            ("aareguru://current/Bern", "get_current", ("Bern",)),
            ("aareguru://today/Thun", "get_today", ("Thun",)),
            ("aareguru://forecast/Olten", "get_forecast", ("Olten",)),
            (
                "aareguru://history/Bern/-7 days/now",
                "get_history",
                ("Bern", "-7 days", "now"),
            ),
        ],
    )
    async def test_async_resources_delegate(
        self, uri: str, target: str, expected_args: tuple[str, ...]
    ) -> None:
        with patch(
            f"aareguru_mcp.resources.{target}", AsyncMock(return_value="PAYLOAD")
        ) as mock:
            async with Client(server.mcp) as client:
                contents = await client.read_resource(uri)
        assert contents[0].text == "PAYLOAD"
        mock.assert_awaited_once_with(*expected_args)

    @pytest.mark.parametrize(
        ("uri", "target"),
        [
            ("aareguru://safety-levels", "get_safety_levels"),
            ("aareguru://thresholds", "get_thresholds"),
        ],
    )
    async def test_sync_resources_delegate(self, uri: str, target: str) -> None:
        with patch(f"aareguru_mcp.resources.{target}", return_value="STATIC") as mock:
            async with Client(server.mcp) as client:
                contents = await client.read_resource(uri)
        assert contents[0].text == "STATIC"
        mock.assert_called_once_with()


class TestShopCatalogResource:
    async def test_returns_json_catalog(self) -> None:
        catalog = {"products": [{"id": 1}], "count": 1}
        with patch("aareguru_mcp.server.ShopService") as MockService:
            MockService.return_value.list_products = AsyncMock(return_value=catalog)
            result = await server.shop_catalog_resource()
        assert json.loads(result) == catalog

    async def test_service_failure_returns_error_json(self) -> None:
        with patch("aareguru_mcp.server.ShopService") as MockService:
            MockService.return_value.list_products = AsyncMock(
                side_effect=RuntimeError("shop down")
            )
            result = await server.shop_catalog_resource()
        assert json.loads(result) == {"error": "shop down"}


# ---------------------------------------------------------------------------
# Registered prompts
# ---------------------------------------------------------------------------


class TestPromptWrappers:
    async def _prompt(
        self, name: str, target: str, args: dict[str, str]
    ) -> tuple[str, Any]:
        with patch(
            f"aareguru_mcp.prompts.{target}", AsyncMock(return_value="PROMPT")
        ) as mock:
            async with Client(server.mcp) as client:
                result = await client.get_prompt(name, args)
        return result.messages[0].content.text, mock

    async def test_daily_swimming_report(self) -> None:
        text, mock = await self._prompt(
            "daily-swimming-report", "daily_swimming_report", {"city": "Thun"}
        )
        assert text == "PROMPT"
        assert mock.await_args.args[0] == "Thun"

    async def test_compare_swimming_spots(self) -> None:
        text, mock = await self._prompt(
            "compare-swimming-spots", "compare_swimming_spots", {}
        )
        assert text == "PROMPT"
        mock.assert_awaited_once()

    async def test_weekly_trend_analysis(self) -> None:
        text, mock = await self._prompt(
            "weekly-trend-analysis", "weekly_trend_analysis", {"city": "Olten"}
        )
        assert text == "PROMPT"
        assert mock.await_args.args[0] == "Olten"

    async def test_shop_browse(self) -> None:
        text, mock = await self._prompt("shop-browse", "shop_browse", {"search": "hat"})
        assert text == "PROMPT"
        mock.assert_awaited_once_with("hat")

    async def test_shop_checkout(self) -> None:
        text, mock = await self._prompt(
            "shop-checkout", "shop_checkout", {"items": "1x"}
        )
        assert text == "PROMPT"
        mock.assert_awaited_once_with("1x")


# ---------------------------------------------------------------------------
# Registered pass-through tools
# ---------------------------------------------------------------------------


class TestToolWrappers:
    @pytest.mark.parametrize(
        ("tool", "target", "args", "expected_call"),
        [
            ("compare_cities", "compare_cities", {"cities": ["Bern"]}, (["Bern"],)),
            ("get_forecasts", "get_forecasts", {"cities": ["Bern"]}, (["Bern"],)),
            ("list_shop_products", "list_shop_products", {"search": "hat"}, ("hat",)),
            ("get_shop_product", "get_shop_product", {"product_id": 5}, (5,)),
            (
                "create_checkout_session",
                "create_checkout_session",
                {"items": [{"product_id": 1}]},
                ([{"product_id": 1}],),
            ),
            (
                "update_checkout_session",
                "update_checkout_session",
                {"session_id": "s", "billing": {"first_name": "A"}},
                ("s", {"first_name": "A"}, None),
            ),
            (
                "cancel_checkout_session",
                "cancel_checkout_session",
                {"session_id": "s"},
                ("s",),
            ),
        ],
    )
    async def test_tool_delegates_to_tools_module(
        self,
        tool: str,
        target: str,
        args: dict[str, Any],
        expected_call: tuple[Any, ...],
    ) -> None:
        with patch(
            f"aareguru_mcp.tools.{target}", AsyncMock(return_value={"ok": True})
        ) as mock:
            async with Client(server.mcp) as client:
                result = await client.call_tool(tool, args)
        assert result.structured_content == {"ok": True}
        mock.assert_awaited_once_with(*expected_call)


# ---------------------------------------------------------------------------
# City elicitation (_elicit_city + current temperature / conditions / flow)
# ---------------------------------------------------------------------------


class TestElicitCity:
    async def test_city_list_failure_returns_none(self) -> None:
        with patch("aareguru_mcp.server.AareguruService") as MockService:
            MockService.return_value.get_cities_list = AsyncMock(
                side_effect=RuntimeError("api down")
            )
            ctx = _ctx()
            assert await server._elicit_city(ctx, "bad") is None
        ctx.elicit.assert_not_called()

    async def test_accepted_choice_is_returned(self) -> None:
        with patch("aareguru_mcp.server.AareguruService") as MockService:
            MockService.return_value.get_cities_list = AsyncMock(
                return_value=[{"city": "Thun"}, {"city": "Bern"}]
            )
            ctx = _ctx(_accepted("Thun"))
            assert await server._elicit_city(ctx, "bad") == "Thun"
        # The offered choices are sorted
        assert ctx.elicit.await_args.args[1] == ["Bern", "Thun"]

    async def test_declined_returns_none(self) -> None:
        with patch("aareguru_mcp.server.AareguruService") as MockService:
            MockService.return_value.get_cities_list = AsyncMock(
                return_value=[{"city": "Bern"}]
            )
            assert await server._elicit_city(_ctx(DeclinedElicitation()), "bad") is None


@pytest.mark.parametrize(
    ("tool", "method"),
    [
        (server.get_current_temperature_tool, "get_current_temperature"),
        (server.get_current_conditions_tool, "get_current_conditions"),
        (server.get_flow_danger_level_tool, "get_flow_danger_level"),
    ],
)
class TestCityToolErrorHandling:
    async def test_unknown_city_retries_with_chosen_city(
        self, tool: Any, method: str
    ) -> None:
        with (
            patch("aareguru_mcp.server.AareguruService") as MockService,
            patch("aareguru_mcp.server._elicit_city", AsyncMock(return_value="Thun")),
        ):
            svc = MockService.return_value
            setattr(
                svc,
                method,
                AsyncMock(
                    side_effect=[ValueError("bad"), {"city": "Thun", "danger_level": 1}]
                ),
            )
            result = await tool("Nowhere", _ctx())
        assert result["city"] == "Thun"
        assert getattr(svc, method).await_args.args == ("Thun",)

    async def test_unknown_city_without_choice_returns_error(
        self, tool: Any, method: str
    ) -> None:
        with (
            patch("aareguru_mcp.server.AareguruService") as MockService,
            patch("aareguru_mcp.server._elicit_city", AsyncMock(return_value=None)),
        ):
            setattr(
                MockService.return_value,
                method,
                AsyncMock(side_effect=ValueError("bad")),
            )
            result = await tool("Nowhere", _ctx())
        assert "Nowhere" in result["error"]
        assert "nicht gefunden" in result["error"]

    async def test_unexpected_error_returns_error_dict(
        self, tool: Any, method: str
    ) -> None:
        with patch("aareguru_mcp.server.AareguruService") as MockService:
            setattr(
                MockService.return_value,
                method,
                AsyncMock(side_effect=RuntimeError("kaputt")),
            )
            result = await tool("Bern", _ctx())
        assert result == {"error": "kaputt", "city": "Bern"}


class TestCurrentTemperatureSuccess:
    async def test_returns_service_result(self) -> None:
        with patch("aareguru_mcp.server.AareguruService") as MockService:
            MockService.return_value.get_current_temperature = AsyncMock(
                return_value={"temperature": 17.2}
            )
            result = await server.get_current_temperature_tool("Bern", _ctx())
        assert result == {"temperature": 17.2}


# ---------------------------------------------------------------------------
# Flow danger confirmation
# ---------------------------------------------------------------------------


class TestFlowDangerConfirmation:
    def _service(self, **result: Any) -> Any:
        patcher = patch("aareguru_mcp.server.AareguruService")
        MockService = patcher.start()
        MockService.return_value.get_flow_danger_level = AsyncMock(return_value=result)
        return patcher

    async def test_low_danger_skips_elicitation(self) -> None:
        patcher = self._service(city="Bern", flow=80, danger_level=1)
        try:
            ctx = _ctx()
            result = await server.get_flow_danger_level_tool("Bern", ctx)
        finally:
            patcher.stop()
        assert result["flow"] == 80
        ctx.elicit.assert_not_called()

    async def test_missing_danger_level_treated_as_safe(self) -> None:
        patcher = self._service(city="Bern", flow=80)
        try:
            ctx = _ctx()
            await server.get_flow_danger_level_tool("Bern", ctx)
        finally:
            patcher.stop()
        ctx.elicit.assert_not_called()

    async def test_high_danger_confirmed_returns_full_result(self) -> None:
        patcher = self._service(
            city="Bern", flow=350, danger_level=4, safety_assessment="Hoch"
        )
        try:
            result = await server.get_flow_danger_level_tool(
                "Bern", _ctx(_accepted("show"))
            )
        finally:
            patcher.stop()
        assert result["flow"] == 350
        assert "warning" not in result

    async def test_high_danger_cancelled_returns_minimal_result(self) -> None:
        patcher = self._service(
            city="Bern",
            flow=350,
            danger_level=4,
            safety_assessment="Hoch",
            extra="hidden",
        )
        try:
            result = await server.get_flow_danger_level_tool(
                "Bern", _ctx(_accepted("cancel"))
            )
        finally:
            patcher.stop()
        assert result == {
            "city": "Bern",
            "flow": 350,
            "danger_level": 4,
            "safety_assessment": "Hoch",
            "warning": "Auf Wunsch des Benutzers abgebrochen.",
        }

    async def test_high_danger_declined_returns_minimal_result(self) -> None:
        patcher = self._service(city="Bern", flow=500, danger_level=5)
        try:
            result = await server.get_flow_danger_level_tool(
                "Bern", _ctx(DeclinedElicitation())
            )
        finally:
            patcher.stop()
        assert result["warning"] == "Auf Wunsch des Benutzers abgebrochen."
        assert result["safety_assessment"] == "Gefährlich"


# ---------------------------------------------------------------------------
# _estimate_days
# ---------------------------------------------------------------------------


class TestEstimateDays:
    def test_relative_expression(self) -> None:
        assert server._estimate_days("-7 days") == pytest.approx(7, abs=0.1)

    def test_future_timestamp_clamped_to_zero(self) -> None:
        assert server._estimate_days("4102444800") == 0.0  # year 2100

    def test_unparseable_input_returns_zero(self) -> None:
        with patch(
            "aareguru_mcp.client.AareguruClient._resolve_timestamp",
            return_value="not-a-number",
        ):
            assert server._estimate_days("garbage") == 0.0


# ---------------------------------------------------------------------------
# complete_checkout elicitation
# ---------------------------------------------------------------------------


class TestCompleteCheckoutTool:
    async def test_success_does_not_elicit(self) -> None:
        with patch("aareguru_mcp.server.ShopService") as MockService:
            MockService.return_value.complete_checkout = AsyncMock(
                return_value={"status": "completed"}
            )
            ctx = _ctx()
            result = await server.complete_checkout_tool("s1", ctx)
        assert result == {"status": "completed"}
        ctx.elicit.assert_not_called()

    async def test_missing_billing_with_answer_adds_hint(self) -> None:
        error = {
            "error": "Billing address required. Call update_checkout_session first."
        }
        with patch("aareguru_mcp.server.ShopService") as MockService:
            MockService.return_value.complete_checkout = AsyncMock(return_value=error)
            result = await server.complete_checkout_tool(
                "s1", _ctx(_accepted("Hans Muster"))
            )
        assert result["error"] == error["error"]
        assert "update_checkout_session" in result["hint"]

    async def test_missing_billing_declined_returns_plain_error(self) -> None:
        error = {"error": "Billing address required."}
        with patch("aareguru_mcp.server.ShopService") as MockService:
            MockService.return_value.complete_checkout = AsyncMock(return_value=error)
            result = await server.complete_checkout_tool(
                "s1", _ctx(DeclinedElicitation())
            )
        assert result == error

    async def test_other_errors_do_not_elicit(self) -> None:
        error = {"error": "Session 'x' not found."}
        with patch("aareguru_mcp.server.ShopService") as MockService:
            MockService.return_value.complete_checkout = AsyncMock(return_value=error)
            ctx = _ctx()
            result = await server.complete_checkout_tool("x", ctx)
        assert result == error
        ctx.elicit.assert_not_called()


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------


class TestEntryPoints:
    def test_entry_point_runs_stdio(self) -> None:
        with patch.object(server.mcp, "run") as mock_run:
            server.entry_point()
        mock_run.assert_called_once_with()

    def test_run_http_uses_configured_host_and_port(self) -> None:
        with patch.object(server.mcp, "run") as mock_run:
            server.run_http()
        mock_run.assert_called_once_with(
            transport="http",
            host=server.settings.http_host,
            port=server.settings.http_port,
        )

    def test_app_alias_is_mcp(self) -> None:
        assert server.app is server.mcp


@pytest.mark.filterwarnings("ignore:.*found in sys.modules:RuntimeWarning")
def test_running_server_module_as_script_starts_stdio() -> None:
    import runpy

    with patch("fastmcp.FastMCP.run") as mock_run:
        runpy.run_module("aareguru_mcp.server", run_name="__main__")
    mock_run.assert_called_once_with()


# ---------------------------------------------------------------------------
# Server instructions steer Claude toward the visual tools
# ---------------------------------------------------------------------------

_UI_TOOLS = [
    "conditions_dashboard",
    "temperature_card",
    "flow_card",
    "safety_briefing",
    "weather_card",
    "sun_card",
    "forecast_view",
    "intraday_view",
    "historical_chart",
    "compare_cities_table",
    "city_finder_view",
    "aare_map",
    "shop_catalog_view",
    "product_view",
    "shop_cart_view",
]


class TestServerInstructions:
    async def _registered_tools(self) -> set[str]:
        async with Client(server.mcp) as client:
            return {tool.name for tool in await client.list_tools()}

    def test_keeps_the_original_guidance(self) -> None:
        text = server.mcp.instructions or ""
        assert "Aare river" in text
        assert "220 m³/s" in text and "300 m³/s" in text
        assert "geil aber chli chalt" in text

    async def test_every_ui_tool_is_registered_and_named_in_instructions(self) -> None:
        text = server.mcp.instructions or ""
        registered = await self._registered_tools()
        for name in _UI_TOOLS:
            assert name in registered, f"{name} is not a registered tool"
            assert name in text, f"{name} is missing from the instructions"

    async def test_instructions_reference_only_real_tools(self) -> None:
        import re

        text = server.mcp.instructions or ""
        mentioned = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", text))
        assert mentioned, "expected tool names in the instructions"
        unknown = mentioned - await self._registered_tools()
        assert not unknown, f"instructions name unknown tools: {sorted(unknown)}"

    def test_explains_language_parameter(self) -> None:
        text = server.mcp.instructions or ""
        assert "lang" in text
        assert "de, en, fr or it" in text

    def test_keeps_safety_in_text_and_gates_checkout(self) -> None:
        text = server.mcp.instructions or ""
        assert "danger level" in text and "in text" in text
        assert "complete_checkout" in text and "confirmed" in text

    def test_stays_compact(self) -> None:
        # Sent with every conversation: keep it short.
        assert len(server.mcp.instructions or "") < 3000
