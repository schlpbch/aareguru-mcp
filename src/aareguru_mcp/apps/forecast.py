"""App 4: Forecast view."""

from datetime import datetime as _dt
from typing import Any

import structlog
from fastmcp import FastMCPApp
from prefab_ui.app import PrefabApp
from prefab_ui.components import (
    Alert,
    AlertDescription,
    AlertTitle,
    Badge,
    Card,
    CardContent,
    Column,
    Grid,
    Muted,
    Row,
    Separator,
    Text,
)
from prefab_ui.components.charts import BarChart, ChartSeries, LineChart

from ._constants import (
    _AG_AIR_TEMP,
    _AG_BG_WASSER,
    _AG_BG_WETTER,
    _AG_RADIUS,
    _AG_TXT_PRIMARY,
    _AG_WASSER_FLOW,
    _AG_WASSER_TEMP,
    _DK,
    _FONT_CSS,
    _FONT_INJECTION_ON_MOUNT,
)
from ._helpers import _fmt_flow, _fmt_temp, _safety_badge, _sy_to_icon
from ._i18n import t

logger = structlog.get_logger(__name__)

forecast_app = FastMCPApp("forecast")


@forecast_app.tool()
async def refresh_forecast(city: str) -> dict[str, Any]:
    """Refresh forecast data for a city (called from UI)."""
    from aareguru_mcp.apps import AareguruService

    service = AareguruService()
    return await service.get_current_conditions(city)


@forecast_app.ui()
async def forecast_view(city: str = "Bern", lang: str = "de") -> PrefabApp:
    """Show a 24-hour forecast with air-temperature chart and hourly card strip.

    Displays the 2-hour water temperature trend alongside an hourly weather
    prognosis (MeteoSwiss symbols, air temp, precipitation) for the full day.

    Args:
        city: City identifier (e.g. 'Bern', 'Thun', 'Olten')
    """
    logger.info("app.forecast_view", city=city)
    from aareguru_mcp.apps import AareguruService

    service = AareguruService()
    data = await service.get_current_conditions(city)

    aare = data.get("aare") or {}
    temp: float | None = aare.get("temperature")
    flow: float | None = aare.get("flow")
    forecast_2h: float | None = aare.get("forecast2h")
    forecast_2h_text: str | None = aare.get("forecast2h_text")
    warning: str | None = aare.get("warning")
    location: str = aare.get("location_long") or aare.get("location") or city

    safety_label, safety_variant, _ = _safety_badge(flow, lang=lang)

    # Trend arrow + diff text
    trend_arrow = "→"
    trend_diff: str | None = None
    if temp is not None and forecast_2h is not None:
        diff = forecast_2h - temp
        if diff > 0.2:
            trend_arrow = "↑"
            trend_diff = f"+{diff:.1f}°"
        elif diff < -0.2:
            trend_arrow = "↓"
            trend_diff = f"{diff:.1f}°"
        else:
            trend_arrow = "→"
            trend_diff = t("label_stable", lang)

    forecast_list: list[dict[str, Any]] = data.get("forecast") or []

    # Normalise forecast entries — extract time label once for both chart and strip
    normalised: list[dict[str, Any]] = []
    for entry in forecast_list:
        entry_time = entry.get("time")
        time_label = "—"
        if isinstance(entry_time, int):
            time_label = _dt.fromtimestamp(entry_time).strftime("%H:%M")
        elif isinstance(entry_time, str) and len(entry_time) >= 16:
            time_label = entry_time[11:16]
        normalised.append(
            {
                "time": time_label,
                "sy": entry.get("sy"),
                "tt": entry.get("tt") or entry.get("temperature"),
                "rr": entry.get("rr"),
            }
        )

    # Chart series — air temp + precipitation (drop entries missing air temp)
    chart_data: list[dict[str, Any]] = [
        {
            "Zeit": e["time"],
            "Lufttemp": round(float(e["tt"]), 1),
            "Niederschlag": round(float(e["rr"]), 1) if e["rr"] else 0,
        }
        for e in normalised
        if e["tt"] is not None
    ]

    with Column(gap=0, css_class="p-2 max-w-2xl mx-auto") as view:

        # ── Header ──────────────────────────────────────────────────────────
        Text(
            f"{t('page_forecast', lang)} — {location}",
            css_class=f"text-lg font-black tracking-tight text-[{_AG_TXT_PRIMARY}] dark:text-[{_DK.TXT_PRIMARY}]"
            " text-center uppercase",
        )

        # ── Safety warning ───────────────────────────────────────────────────
        if warning:
            with Alert(variant="destructive", css_class=f"{_AG_RADIUS}"):
                AlertTitle(t("alert_safety_title", lang))
                AlertDescription(warning)

        # ── Current → 2h water temperature cards ────────────────────────────
        with Grid(columns=2, gap=0):
            with Card(
                css_class=f"bg-[{_AG_BG_WASSER}] dark:bg-[{_DK.BG_WASSER}] {_AG_RADIUS}"
            ):
                with CardContent(css_class="p-3 text-center"):
                    Text(
                        _fmt_temp(temp),
                        css_class=f"text-3xl font-black tabular-nums text-[{_AG_WASSER_TEMP}] dark:text-[{_DK.WASSER_TEMP}]",
                    )
                    Muted(
                        t("label_now", lang),
                        css_class=f"text-[10px] uppercase tracking-[0.2em]"
                        f" text-[{_AG_TXT_PRIMARY}]/50 dark:text-[{_DK.TXT_PRIMARY}]/50 mt-0.5",
                    )

            with Card(
                css_class=f"bg-[{_AG_BG_WASSER}]/50 dark:bg-[{_DK.BG_WASSER}]/50 {_AG_RADIUS}"
            ):
                with CardContent(css_class="p-3 text-center"):
                    Text(
                        f"{trend_arrow} {_fmt_temp(forecast_2h)}",
                        css_class=f"text-3xl font-black tabular-nums text-[{_AG_WASSER_TEMP}] dark:text-[{_DK.WASSER_TEMP}]",
                    )
                    Muted(
                        t("label_in_2h", lang),
                        css_class=f"text-[10px] uppercase tracking-[0.2em]"
                        f" text-[{_AG_TXT_PRIMARY}]/50 dark:text-[{_DK.TXT_PRIMARY}]/50 mt-0.5",
                    )
                    if trend_diff:
                        Muted(
                            trend_diff,
                            css_class=f"text-xs font-semibold text-[{_AG_WASSER_TEMP}] dark:text-[{_DK.WASSER_TEMP}] mt-0.5",
                        )
                    if forecast_2h_text:
                        Muted(
                            forecast_2h_text,
                            css_class=f"text-xs text-[{_AG_TXT_PRIMARY}]/50 dark:text-[{_DK.TXT_PRIMARY}]/50 mt-0.5",
                        )

        # Safety + flow row
        with Row(css_class="justify-center gap-2 items-center"):
            Badge(
                label=safety_label,
                variant=safety_variant,
                css_class="text-xs px-2 py-0.5",
            )
            Muted(
                f"{_fmt_flow(flow)} m³/s",
                css_class=f"text-xs text-[{_AG_WASSER_FLOW}] dark:text-[{_DK.WASSER_FLOW}] font-semibold",
            )

        # ── Air temperature chart ────────────────────────────────────────────
        if chart_data:
            Separator(css_class="my-0")
            Text(
                t("section_weather_forecast", lang),
                css_class=f"text-[10px] uppercase tracking-[0.2em]"
                f" text-[{_AG_TXT_PRIMARY}]/50 dark:text-[{_DK.TXT_PRIMARY}]/50 text-center",
            )
            with Card(
                css_class=f"{_AG_RADIUS} border-t-[4px] border-t-[{_AG_BG_WETTER}] dark:border-t-[{_DK.BG_WETTER}]"
            ):
                with CardContent(css_class="pt-3 pb-2 px-3"):
                    LineChart(
                        data=chart_data,
                        series=[
                            ChartSeries(
                                dataKey="Lufttemp",
                                label=t("chart_air_temp_label", lang),
                                color=_AG_AIR_TEMP,
                            )
                        ],
                        xAxis="Zeit",
                        curve="smooth",
                        showDots=False,
                        showLegend=False,
                        height=150,
                    )
                    # Precipitation (mm) is tiny next to air temperature (°C):
                    # its own bar chart keeps both readable.
                    Muted(
                        t("chart_precipitation_label", lang),
                        css_class=f"text-xs font-semibold text-[{_AG_WASSER_FLOW}] dark:text-[{_DK.WASSER_FLOW}] mt-2",
                    )
                    BarChart(
                        data=chart_data,
                        series=[
                            ChartSeries(
                                dataKey="Niederschlag",
                                label=t("chart_precipitation_label", lang),
                                color=_AG_WASSER_FLOW,
                            )
                        ],
                        xAxis="Zeit",
                        showLegend=False,
                        height=90,
                    )

        # ── Hourly card strip ────────────────────────────────────────────────
        if normalised:
            Separator(css_class="my-0")
            Text(
                t("section_hourly_forecast", lang),
                css_class=f"text-[10px] uppercase tracking-[0.2em]"
                f" text-[{_AG_TXT_PRIMARY}]/50 dark:text-[{_DK.TXT_PRIMARY}]/50 text-center",
            )
            with Row(css_class="gap-1.5 overflow-x-auto pb-1 flex-nowrap"):
                for entry in normalised[:24]:
                    with Card(
                        css_class=f"{_AG_RADIUS} bg-[{_AG_BG_WETTER}]/50 dark:bg-[{_DK.BG_WETTER}]/50"
                        " min-w-[52px] flex-shrink-0"
                    ):
                        with CardContent(css_class="p-1.5 text-center"):
                            Muted(
                                entry["time"],
                                css_class=f"text-[10px] text-[{_AG_TXT_PRIMARY}]/50 dark:text-[{_DK.TXT_PRIMARY}]/50",
                            )
                            _sy_to_icon(entry["sy"], css_class="w-5 h-5 my-0.5")
                            Text(
                                _fmt_temp(entry["tt"]),
                                css_class=f"text-xs font-bold tabular-nums"
                                f" text-[{_AG_AIR_TEMP}] dark:text-[{_DK.AIR_TEMP}]",
                            )
                            if entry["rr"]:
                                Muted(
                                    f"{entry['rr']:.1f}mm",
                                    css_class=f"text-[10px] text-[{_AG_TXT_PRIMARY}]/50 dark:text-[{_DK.TXT_PRIMARY}]/50",
                                )

    return PrefabApp(
        view=view,
        state={
            "city": city,
            "current_temp": temp,
            "forecast_2h": forecast_2h,
            "trend": trend_arrow,
            "hours": len(normalised),
        },
        css=[_FONT_CSS],
        on_mount=_FONT_INJECTION_ON_MOUNT,
    )
