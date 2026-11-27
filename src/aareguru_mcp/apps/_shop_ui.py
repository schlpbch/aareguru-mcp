"""Registration helper for shop UIs that load product images."""

from collections.abc import Callable
from typing import Any

from fastmcp import FastMCPApp
from fastmcp.apps import PrefabAppConfig
from fastmcp.apps.config import ResourceCSP, app_config_to_meta_dict
from fastmcp.tools.base import Tool

SHOP_ORIGIN = "https://konsum.aare.guru"


def shop_ui[F: Callable[..., Any]](app: FastMCPApp) -> Callable[[F], F]:
    """Like ``@app.ui()``, but lets the sandboxed view load shop images.

    ``FastMCPApp.ui()`` cannot declare a Content Security Policy, so the tool is
    built here and added with the shop origin allowed in ``resourceDomains``.
    """

    def register(fn: F) -> F:
        config = PrefabAppConfig(
            visibility=["model"],
            csp=ResourceCSP(resource_domains=[SHOP_ORIGIN]),
        )
        meta = {"ui": app_config_to_meta_dict(config)}
        app.add_tool(Tool.from_function(fn, meta=meta))
        return fn

    return register
