"""Shop views must be allowed to load images from the shop origin."""

import pytest
from fastmcp import Client

from aareguru_mcp.server import mcp


@pytest.mark.parametrize(
    "tool_name", ["shop_catalog_view", "product_view", "shop_cart_view"]
)
async def test_shop_view_csp_allows_shop_images(tool_name):
    async with Client(mcp) as client:
        tools = {t.name: t for t in await client.list_tools()}
        uri = tools[tool_name].meta["ui"]["resourceUri"]
        resource = await client.read_resource_mcp(uri)

    domains = resource.contents[0].meta["ui"]["csp"]["resourceDomains"]
    assert "https://konsum.aare.guru" in domains
