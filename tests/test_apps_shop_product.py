"""Branch tests for the product_view app and its refresh_product tool."""

import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from prefab_ui.app import PrefabApp

from aareguru_mcp.apps._i18n import t
from aareguru_mcp.apps.shop_product import product_view, refresh_product

_PRODUCT: dict[str, Any] = {
    "id": 147,
    "name": "Aare Guru Badetuch",
    "price_chf": 39.0,
    "permalink": "https://konsum.aare.guru/shop/badetuch/",
    "short_description": "Short description",
    "on_sale": False,
    "stock_status": "instock",
    "images": ["https://konsum.aare.guru/img/towel.jpg"],
}


async def _render(
    product: dict[str, Any] | None, product_id: int = 147, lang: str = "en"
) -> Any:
    with patch("aareguru_mcp.shop_service.ShopService") as MockService:
        MockService.return_value.get_product = AsyncMock(return_value=product)
        result = await product_view(product_id, lang)
    assert isinstance(result, PrefabApp)
    return result


def _json(result: PrefabApp) -> str:
    return json.dumps(result.to_json())


class TestRefreshProduct:
    async def test_delegates_to_service(self) -> None:
        with patch("aareguru_mcp.shop_service.ShopService") as MockService:
            MockService.return_value.get_product = AsyncMock(return_value=_PRODUCT)
            result = await refresh_product(147)
        assert result == _PRODUCT
        MockService.return_value.get_product.assert_awaited_once_with(147)


class TestNotFound:
    async def test_no_product_id_shows_not_found_alert_without_fetching(self) -> None:
        with patch("aareguru_mcp.shop_service.ShopService") as MockService:
            result = await product_view(0, "en")
        MockService.assert_not_called()
        assert t("alert_product_not_found", "en") in _json(result)

    async def test_service_error_dict_shows_not_found_alert(self) -> None:
        result = await _render({"error": "boom"})
        rendered = _json(result)
        assert t("alert_product_not_found", "en") in rendered
        assert t("alert_product_not_found_desc", "en") in rendered

    async def test_empty_product_shows_not_found_alert(self) -> None:
        result = await _render({})
        assert t("alert_product_not_found", "en") in _json(result)

    async def test_not_found_state_is_empty(self) -> None:
        result = await _render({"error": "boom"})
        assert result.state["name"] is None
        assert result.state["price_chf"] is None
        assert result.state["in_stock"] is False

    @pytest.mark.parametrize("lang", ["de", "en", "fr"])
    async def test_not_found_is_localised(self, lang: str) -> None:
        result = await _render({"error": "x"}, lang=lang)
        assert t("alert_product_not_found", lang) in _json(result)


class TestImages:
    async def test_single_image_has_no_carousel(self) -> None:
        rendered = _json(await _render(_PRODUCT))
        assert "Carousel" not in rendered
        assert "towel.jpg" in rendered

    async def test_multiple_images_render_in_carousel(self) -> None:
        product = dict(
            _PRODUCT,
            images=["https://x/a.jpg", "https://x/b.jpg", "https://x/c.jpg"],
        )
        rendered = _json(await _render(product))
        assert "Carousel" in rendered
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            assert name in rendered

    async def test_no_images_renders_without_image_or_carousel(self) -> None:
        rendered = _json(await _render(dict(_PRODUCT, images=[])))
        assert "Carousel" not in rendered
        assert "towel.jpg" not in rendered


class TestBadges:
    async def test_on_sale_badge_shown(self) -> None:
        rendered = _json(await _render(dict(_PRODUCT, on_sale=True)))
        assert t("label_on_sale", "en") in rendered

    async def test_on_sale_badge_hidden_when_not_on_sale(self) -> None:
        rendered = _json(await _render(_PRODUCT))
        assert t("label_on_sale", "en") not in rendered

    async def test_in_stock_badge(self) -> None:
        rendered = _json(await _render(_PRODUCT))
        assert t("label_in_stock", "en") in rendered
        assert t("label_out_of_stock", "en") not in rendered

    async def test_out_of_stock_badge(self) -> None:
        rendered = _json(await _render(dict(_PRODUCT, stock_status="outofstock")))
        assert t("label_out_of_stock", "en") in rendered


class TestOptionalSections:
    async def test_short_description_rendered(self) -> None:
        assert "Short description" in _json(await _render(_PRODUCT))

    async def test_missing_short_description_and_permalink(self) -> None:
        product = dict(_PRODUCT, short_description="", permalink="")
        rendered = _json(await _render(product))
        assert "Short description" not in rendered
        assert t("label_view_online", "en") not in rendered

    async def test_state_reflects_product(self) -> None:
        result = await _render(_PRODUCT)
        assert result.state == {
            "product_id": 147,
            "name": "Aare Guru Badetuch",
            "price_chf": 39.0,
            "in_stock": True,
        }
