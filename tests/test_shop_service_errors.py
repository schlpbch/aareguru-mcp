"""Error-path tests for ShopService checkout sessions and price parsing."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from aareguru_mcp import shop_service
from aareguru_mcp.shop_service import ShopService, _parse_price


@pytest.fixture(autouse=True)
def _clean_sessions() -> Any:
    shop_service._checkout_sessions.clear()
    yield
    shop_service._checkout_sessions.clear()


def _service(order: dict[str, Any] | None = None) -> tuple[ShopService, MagicMock]:
    product = {
        "id": 1,
        "name": "Mug",
        "prices": {"price": "1250"},
        "images": [],
    }
    client = MagicMock()
    client.get_product = AsyncMock(return_value=product)
    client.clear_cart = AsyncMock()
    client.add_to_cart = AsyncMock(return_value={})
    client.submit_checkout = AsyncMock(
        return_value=(
            order
            if order is not None
            else {"order_id": 77, "payment_result": {"redirect_url": "https://pay/77"}}
        )
    )
    service = ShopService()
    service.client = client
    return service, client


class TestParsePrice:
    def test_minor_units_to_chf(self) -> None:
        assert _parse_price({"price": "4900"}) == 49.0

    def test_falls_back_to_total_price(self) -> None:
        assert _parse_price({"total_price": "250"}) == 2.5

    def test_missing_price_is_zero(self) -> None:
        assert _parse_price({}) == 0.0

    def test_garbage_price_is_zero(self) -> None:
        assert _parse_price({"price": "n/a"}) == 0.0

    def test_none_price_is_zero(self) -> None:
        assert _parse_price({"price": None}) == 0.0


class TestUnknownSession:
    async def test_update_unknown_session(self) -> None:
        service, _ = _service()
        result = await service.update_checkout_session("nope", {"first_name": "A"})
        assert "not found" in result["error"]

    async def test_complete_unknown_session(self) -> None:
        service, client = _service()
        result = await service.complete_checkout("nope")
        assert "not found" in result["error"]
        client.submit_checkout.assert_not_called()

    async def test_get_unknown_session(self) -> None:
        service, _ = _service()
        assert "not found" in (await service.get_session("nope"))["error"]

    async def test_cancel_unknown_session_does_not_clear_cart(self) -> None:
        service, client = _service()
        result = await service.cancel_checkout_session("nope")
        assert "not found" in result["error"]
        client.clear_cart.assert_not_called()


class TestCheckoutLifecycle:
    async def _session_id(self, service: ShopService) -> str:
        created = await service.create_checkout_session(
            [{"product_id": 1, "quantity": 2}]
        )
        return str(created["session_id"])

    async def test_complete_requires_billing(self) -> None:
        service, client = _service()
        sid = await self._session_id(service)
        result = await service.complete_checkout(sid)
        assert "Billing address required" in result["error"]
        client.submit_checkout.assert_not_called()

    async def test_shipping_defaults_to_billing(self) -> None:
        service, client = _service()
        sid = await self._session_id(service)
        billing = {"first_name": "A", "email": "a@example.com"}
        updated = await service.update_checkout_session(sid, billing)
        assert updated["status"] == "ready_for_complete"
        assert updated["shipping"] == billing

        await service.complete_checkout(sid)
        assert client.submit_checkout.call_args.kwargs["shipping"] == billing

    async def test_complete_records_order_and_payment_url(self) -> None:
        service, _ = _service()
        sid = await self._session_id(service)
        await service.update_checkout_session(sid, {"first_name": "A"})
        done = await service.complete_checkout(sid)
        assert done["status"] == "completed"
        assert done["order_id"] == 77
        assert done["continue_url"] == "https://pay/77"

    async def test_complete_tolerates_missing_payment_result(self) -> None:
        service, _ = _service(order={"order_id": 9, "payment_result": None})
        sid = await self._session_id(service)
        await service.update_checkout_session(sid, {"first_name": "A"})
        done = await service.complete_checkout(sid)
        assert done["order_id"] == 9
        assert done["continue_url"] is None

    async def test_cancel_removes_session_and_clears_cart(self) -> None:
        service, client = _service()
        sid = await self._session_id(service)
        client.clear_cart.reset_mock()  # creating the session already cleared once
        result = await service.cancel_checkout_session(sid)
        assert result == {"session_id": sid, "status": "canceled"}
        client.clear_cart.assert_awaited_once()
        assert "not found" in (await service.get_session(sid))["error"]

    async def test_line_item_totals(self) -> None:
        service, _ = _service()
        created = await service.create_checkout_session(
            [{"product_id": 1, "quantity": 2}]
        )
        assert created["total_chf"] == 25.0

    async def test_create_rejects_empty_items(self) -> None:
        service, client = _service()
        result = await service.create_checkout_session([])
        assert "at least one product" in result["error"]
        client.clear_cart.assert_not_called()

    async def test_get_session_returns_current_state(self) -> None:
        service, _ = _service()
        sid = await self._session_id(service)
        state = await service.get_session(sid)
        assert state["session_id"] == sid
        assert state["status"] == "incomplete"
        assert state["total_chf"] == 25.0
