"""Views loading external resources must declare those origins in their CSP."""

import re

import pytest
from fastmcp import Client

from aareguru_mcp.apps.map import _build_map_html
from aareguru_mcp.server import mcp


async def _resource_domains(tool_name: str) -> list[str]:
    async with Client(mcp) as client:
        tools = {t.name: t for t in await client.list_tools()}
        uri = tools[tool_name].meta["ui"]["resourceUri"]
        resource = await client.read_resource_mcp(uri)
    return resource.contents[0].meta["ui"]["csp"]["resourceDomains"]


@pytest.mark.parametrize(
    "tool_name", ["shop_catalog_view", "product_view", "shop_cart_view"]
)
async def test_shop_view_csp_allows_shop_images(tool_name):
    assert "https://konsum.aare.guru" in await _resource_domains(tool_name)


async def test_map_csp_allows_every_loaded_origin():
    html = _build_map_html([], None)
    # Everything fetched by the page, excluding the attribution hyperlink
    loaded = set(re.findall(r"'(https://[^/']+)/", html))

    assert len(loaded) == 3
    assert loaded <= set(await _resource_domains("aare_map"))
