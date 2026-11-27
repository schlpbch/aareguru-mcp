"""Tests for ShopClient (WooCommerce Store API) using httpx.MockTransport.

The real client code runs end to end; only the network transport is faked.
"""

import json
from collections.abc import Callable

import httpx
import pytest

from aareguru_mcp.shop_client import _STORE_API, ShopClient

Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler) -> tuple[ShopClient, list[httpx.Request]]:
    """Build a ShopClient whose HTTP layer is routed to `handler`."""
    seen: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = ShopClient()
    client._http = httpx.AsyncClient(
        transport=httpx.MockTransport(recording),
        headers={"Content-Type": "application/json"},
    )
    return client, seen


def _session_headers(nonce: str = "n1", token: str = "t1") -> dict[str, str]:
    return {"Nonce": nonce, "Cart-Token": token}


class TestSingleton:
    def test_get_instance_returns_same_object(self) -> None:
        ShopClient._instance = None
        try:
            assert ShopClient.get_instance() is ShopClient.get_instance()
        finally:
            ShopClient._instance = None


class TestSessionHeaders:
    async def test_captures_nonce_and_cart_token(self) -> None:
        client, _ = _client(
            lambda r: httpx.Response(200, json={}, headers=_session_headers())
        )
        await client.get_cart()
        assert client._nonce == "n1"
        assert client._cart_token == "t1"

    async def test_accepts_alternate_nonce_header_name(self) -> None:
        client, _ = _client(
            lambda r: httpx.Response(
                200, json={}, headers={"X-WC-Store-API-Nonce": "alt"}
            )
        )
        await client.get_cart()
        assert client._nonce == "alt"

    async def test_nonce_rolls_forward_on_each_response(self) -> None:
        nonces = iter(["first", "second"])
        client, _ = _client(
            lambda r: httpx.Response(200, json={}, headers={"Nonce": next(nonces)})
        )
        await client.get_cart()
        await client.get_cart()
        assert client._nonce == "second"

    async def test_missing_headers_leave_state_untouched(self) -> None:
        client, _ = _client(lambda r: httpx.Response(200, json={}))
        client._nonce, client._cart_token = "keep", "keep-token"
        await client.get_cart()
        assert (client._nonce, client._cart_token) == ("keep", "keep-token")

    def test_write_headers_omit_cart_token_when_absent(self) -> None:
        client = ShopClient()
        client._nonce = "n"
        assert client._write_headers() == {"X-WC-Store-API-Nonce": "n"}

    def test_write_headers_include_cart_token(self) -> None:
        client = ShopClient()
        client._nonce, client._cart_token = "n", "t"
        assert client._write_headers() == {
            "X-WC-Store-API-Nonce": "n",
            "Cart-Token": "t",
        }


class TestEnsureNonce:
    async def test_initialises_session_once(self) -> None:
        client, seen = _client(
            lambda r: httpx.Response(200, json={}, headers=_session_headers())
        )
        await client._ensure_nonce()
        await client._ensure_nonce()
        assert len(seen) == 1
        assert seen[0].url == f"{_STORE_API}/cart"

    async def test_concurrent_calls_initialise_only_once(self) -> None:
        import asyncio

        client, seen = _client(
            lambda r: httpx.Response(200, json={}, headers=_session_headers())
        )
        await asyncio.gather(*(client._ensure_nonce() for _ in range(5)))
        assert len(seen) == 1

    async def test_session_set_up_by_another_task_while_waiting_for_lock(self) -> None:
        import asyncio

        client, seen = _client(
            lambda r: httpx.Response(200, json={}, headers=_session_headers())
        )
        await client._init_lock.acquire()
        task = asyncio.create_task(client._ensure_nonce())
        await asyncio.sleep(0)  # task is now blocked waiting for the lock
        client._nonce, client._cart_token = "n", "t"
        client._init_lock.release()
        await task
        assert seen == []

    async def test_refetches_when_cart_token_missing(self) -> None:
        client, seen = _client(
            lambda r: httpx.Response(200, json={}, headers=_session_headers())
        )
        client._nonce = "only-nonce"
        await client._ensure_nonce()
        assert len(seen) == 1
        assert client._cart_token == "t1"

    async def test_http_error_propagates(self) -> None:
        client, _ = _client(lambda r: httpx.Response(503))
        with pytest.raises(httpx.HTTPStatusError):
            await client._ensure_nonce()


class TestReads:
    async def test_get_products_sends_per_page(self) -> None:
        client, seen = _client(lambda r: httpx.Response(200, json=[{"id": 1}]))
        assert await client.get_products(per_page=5) == [{"id": 1}]
        assert seen[0].url.params["per_page"] == "5"
        assert "search" not in seen[0].url.params

    async def test_get_products_sends_search(self) -> None:
        client, seen = _client(lambda r: httpx.Response(200, json=[]))
        await client.get_products(search="hoodie")
        assert seen[0].url.params["search"] == "hoodie"

    async def test_get_product(self) -> None:
        client, seen = _client(lambda r: httpx.Response(200, json={"id": 42}))
        assert await client.get_product(42) == {"id": 42}
        assert seen[0].url.path.endswith("/products/42")

    async def test_get_product_not_found_raises(self) -> None:
        client, _ = _client(lambda r: httpx.Response(404))
        with pytest.raises(httpx.HTTPStatusError):
            await client.get_product(999)

    async def test_get_cart_sends_session_headers(self) -> None:
        client, seen = _client(lambda r: httpx.Response(200, json={"items": []}))
        client._nonce, client._cart_token = "n", "t"
        await client.get_cart()
        assert seen[0].headers["X-WC-Store-API-Nonce"] == "n"
        assert seen[0].headers["Cart-Token"] == "t"


class TestCartWrites:
    async def test_add_to_cart_posts_item_with_session_headers(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(200, json={}, headers=_session_headers("n", "t"))
            return httpx.Response(200, json={"key": "k"}, headers={"Nonce": "n2"})

        client, seen = _client(handler)
        result = await client.add_to_cart(7, quantity=3)

        assert result == {"key": "k"}
        post = seen[-1]
        assert post.method == "POST"
        assert post.url.path.endswith("/cart/add-item")
        assert json.loads(post.content) == {"id": 7, "quantity": 3}
        assert post.headers["X-WC-Store-API-Nonce"] == "n"
        assert post.headers["Cart-Token"] == "t"
        assert client._nonce == "n2"

    async def test_add_to_cart_unauthorized_raises(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(200, json={}, headers=_session_headers())
            return httpx.Response(401)

        client, _ = _client(handler)
        with pytest.raises(httpx.HTTPStatusError):
            await client.add_to_cart(1)

    async def test_clear_cart_deletes_items(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(200, json={}, headers=_session_headers())
            return httpx.Response(200, json={}, headers={"Nonce": "n2"})

        client, seen = _client(handler)
        await client.clear_cart()
        assert seen[-1].method == "DELETE"
        assert seen[-1].url.path.endswith("/cart/items")
        assert client._nonce == "n2"


class TestCheckout:
    def _handler(self, default_method: str = "postfinancecheckout_6") -> Handler:
        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if request.method == "GET" and path.endswith("/cart"):
                return httpx.Response(200, json={}, headers=_session_headers())
            if request.method == "GET" and path.endswith("/checkout"):
                return httpx.Response(200, json={"payment_method": default_method})
            if request.method == "POST" and path.endswith("/checkout"):
                return httpx.Response(
                    200,
                    json={
                        "order_id": 5,
                        "payment_result": {"redirect_url": "https://pay.example/5"},
                    },
                )
            return httpx.Response(500)

        return handler

    async def test_default_payment_method_is_looked_up(self) -> None:
        client, _ = _client(self._handler("postfinancecheckout_9"))
        client._nonce, client._cart_token = "n", "t"
        assert await client._default_payment_method() == "postfinancecheckout_9"

    async def test_default_payment_method_empty_when_missing(self) -> None:
        client, _ = _client(lambda r: httpx.Response(200, json={}))
        assert await client._default_payment_method() == ""

    async def test_submit_checkout_uses_store_default_method(self) -> None:
        client, seen = _client(self._handler("postfinancecheckout_6"))
        billing = {"first_name": "A", "email": "a@example.com"}
        shipping = {"first_name": "B"}

        result = await client.submit_checkout(billing, shipping)

        assert result["order_id"] == 5
        body = json.loads(seen[-1].content)
        assert body["payment_method"] == "postfinancecheckout_6"
        assert body["billing_address"] == billing
        assert body["shipping_address"] == shipping
        assert seen[-1].headers["Cart-Token"] == "t1"

    async def test_submit_checkout_explicit_method_skips_lookup(self) -> None:
        client, seen = _client(self._handler())
        await client.submit_checkout({}, {}, payment_method="bacs")
        gets_to_checkout = [
            r for r in seen if r.method == "GET" and r.url.path.endswith("/checkout")
        ]
        assert gets_to_checkout == []
        assert json.loads(seen[-1].content)["payment_method"] == "bacs"

    async def test_submit_checkout_error_propagates(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(
                    200, json={"payment_method": "x"}, headers=_session_headers()
                )
            return httpx.Response(400)

        client, _ = _client(handler)
        with pytest.raises(httpx.HTTPStatusError):
            await client.submit_checkout({}, {})


class TestClose:
    async def test_close_closes_http_client(self) -> None:
        client, _ = _client(lambda r: httpx.Response(200, json={}))
        await client.close()
        assert client._http.is_closed
