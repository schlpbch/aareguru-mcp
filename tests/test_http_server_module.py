"""Tests for the aareguru_mcp.http_server module (ASGI app + main entry point)."""

import runpy
import sys
from unittest.mock import patch

import pytest
from starlette.testclient import TestClient

from aareguru_mcp import http_server


class TestHttpApp:
    def test_module_exposes_asgi_app(self) -> None:
        assert callable(http_server.http_app)

    def test_health_endpoint_served_by_app(self) -> None:
        with TestClient(http_server.http_app) as client:
            response = client.get("/health")
        assert response.status_code == 200

    def test_settings_loaded_at_import(self) -> None:
        assert http_server.settings.http_port > 0
        assert http_server.settings.http_host


class TestMain:
    def test_main_runs_http_transport_with_configured_host_and_port(self) -> None:
        with patch.object(http_server.mcp, "run") as mock_run:
            http_server.main()
        mock_run.assert_called_once_with(
            transport="http",
            host=http_server.settings.http_host,
            port=http_server.settings.http_port,
        )

    def test_main_logs_startup_details(self) -> None:
        with (
            patch.object(http_server.mcp, "run"),
            patch.object(http_server.logger, "info") as mock_info,
        ):
            http_server.main()
        mock_info.assert_called_once()
        event = mock_info.call_args.args[0]
        kwargs = mock_info.call_args.kwargs
        assert event == "starting_aareguru_mcp_http_server"
        assert kwargs["host"] == http_server.settings.http_host
        assert kwargs["port"] == http_server.settings.http_port
        assert kwargs["version"] == http_server.settings.app_version
        assert kwargs["url"] == (
            f"http://{http_server.settings.http_host}:{http_server.settings.http_port}"
        )

    def test_main_propagates_startup_failure(self) -> None:
        with patch.object(http_server.mcp, "run", side_effect=OSError("port in use")):
            try:
                http_server.main()
            except OSError as exc:
                assert "port in use" in str(exc)
            else:  # pragma: no cover
                raise AssertionError("expected OSError to propagate")

    def test_running_as_script_calls_main(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # runpy warns if the module is already imported; drop it for this run only
        monkeypatch.delitem(sys.modules, "aareguru_mcp.http_server")
        with patch("aareguru_mcp.server.mcp.run") as mock_run:
            runpy.run_module("aareguru_mcp.http_server", run_name="__main__")
        mock_run.assert_called_once()
        assert mock_run.call_args.kwargs["transport"] == "http"
