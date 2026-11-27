"""Registration helper for UIs that load resources from external origins."""

from collections.abc import Callable
from typing import Any

from fastmcp import FastMCPApp
from fastmcp.apps import PrefabAppConfig
from fastmcp.apps.config import ResourceCSP, app_config_to_meta_dict
from fastmcp.tools.base import Tool

SHOP_DOMAINS = ["https://konsum.aare.guru"]

MAP_DOMAINS = [
    "https://unpkg.com",  # Leaflet script and stylesheet
    "https://wmts.geo.admin.ch",  # swisstopo base map tiles
    "https://server.arcgisonline.com",  # Esri satellite tiles
]


def ui_with_domains[F: Callable[..., Any]](
    app: FastMCPApp, domains: list[str]
) -> Callable[[F], F]:
    """Like ``@app.ui()``, but lets the sandboxed view load from ``domains``.

    ``FastMCPApp.ui()`` cannot declare a Content Security Policy, so the tool is
    built here and added with the origins listed in ``resourceDomains``.
    """

    def register(fn: F) -> F:
        config = PrefabAppConfig(
            visibility=["model"],
            csp=ResourceCSP(resource_domains=domains),
        )
        meta = {"ui": app_config_to_meta_dict(config)}
        app.add_tool(Tool.from_function(fn, meta=meta))
        return fn

    return register
