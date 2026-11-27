"""App 7: Safety briefing."""

from typing import Any

import structlog
from fastmcp import FastMCPApp
from prefab_ui.app import PrefabApp
from prefab_ui.components import (
    Card,
    CardContent,
    Column,
    Muted,
    Row,
    Separator,
    Text,
)

from ._constants import (
    _AG_RADIUS,
    _AG_TXT_PRIMARY,
    _BAFU_LEVELS,
    _DK,
    _FONT_CSS,
    _FONT_INJECTION_ON_MOUNT,
)
from ._helpers import _bafu_level
from ._i18n import t

logger = structlog.get_logger(__name__)

safety_app = FastMCPApp("safety")

# The level-1 accent (#00b2aa) works for borders but is only ~2.5:1 as text on
# white; use the AA-compliant teal from _SAFETY_LEVELS for text instead.
_TEXT_COLOR_LIGHT = {1: "#007d76"}


def _text_color(level: int, accent: str) -> str:
    return _TEXT_COLOR_LIGHT.get(level, accent)


@safety_app.tool()
async def refresh_safety(city: str) -> dict[str, Any]:
    """Refresh safety data for a city (called from UI)."""
    from aareguru_mcp.apps import AareguruService

    service = AareguruService()
    return await service.get_current_conditions(city)


@safety_app.ui()
async def safety_briefing(city: str = "Bern", lang: str = "de") -> PrefabApp:
    """Show the official BAFU 1–5 danger level scale with the current reading highlighted.

    Translates the hydrological danger level into plain swimmer guidance,
    using the actual flow_gefahrenstufe from the API where available.

    Args:
        city: City identifier (e.g. 'Bern', 'Thun', 'Olten')
    """
    logger.info("app.safety_briefing", city=city)
    from aareguru_mcp.apps import AareguruService

    service = AareguruService()
    data = await service.get_current_conditions(city)

    aare: dict[str, Any] = data.get("aare") or {}
    flow: float | None = aare.get("flow")
    height: float | None = aare.get("height")
    gefahrenstufe: int | None = aare.get("flow_gefahrenstufe")
    location: str = aare.get("location_long") or aare.get("location") or city

    level = _bafu_level(flow, gefahrenstufe)
    _, _de_label, level_color, level_color_dk, _de_guidance, _de_description = (
        _BAFU_LEVELS[level - 1]
    )
    level_text = _text_color(level, level_color)
    level_label = t(f"bafu_{level}_label", lang)
    guidance = t(f"bafu_{level}_guidance", lang)
    description = t(f"bafu_{level}_desc", lang)

    with Column(gap=0, css_class="p-2 max-w-xl mx-auto") as view:
        Text(
            f"{t('page_safety', lang)} — {location}",
            css_class=f"text-base font-black tracking-tight text-[{_AG_TXT_PRIMARY}] dark:text-[{_DK.TXT_PRIMARY}]"
            " text-center uppercase",
        )

        # Current level hero card
        with Card(
            css_class=f"{_AG_RADIUS} border-l-[4px] border-l-[{level_color}] dark:border-l-[{level_color_dk}]"
        ):
            with CardContent(css_class="p-2"):
                with Row(css_class="items-center gap-1"):
                    Text(
                        str(level),
                        css_class=f"text-3xl font-black w-8 text-center flex-shrink-0"
                        f" text-[{level_text}] dark:text-[{level_color_dk}]",
                    )
                    with Column(css_class="flex-1"):
                        Text(
                            level_label,
                            css_class=f"text-sm font-black text-[{level_text}] dark:text-[{level_color_dk}]",
                        )
                        Text(
                            guidance,
                            css_class=f"text-xs font-semibold text-[{_AG_TXT_PRIMARY}] dark:text-[{_DK.TXT_PRIMARY}]",
                        )
                        Muted(
                            description,
                            css_class=f"text-[10px] text-[{_AG_TXT_PRIMARY}]/80 dark:text-[{_DK.TXT_PRIMARY}]/90",
                        )
        """ FIXME
                     with Column(css_class="items-end flex-shrink-0 gap-0.5 pink"):
                        Text(
                            f"{_fmt_flow(flow)} m³/s",
                            css_class=f"text-base font-black tabular-nums"
                            f" text-[{_AG_WASSER_FLOW}] dark:text-[{_DK.WASSER_FLOW}]",
                        )
                        Muted(
                            "Abfluss",
                            css_class=f"text-[10px] uppercase tracking-[0.15em]"
                            f" text-[{_AG_TXT_PRIMARY}]/50 dark:text-[{_DK.TXT_PRIMARY}]/50",
                        )
                        Text(
                            f"{height:.2f} m" if height is not None else "—",
                            css_class=f"text-base font-black tabular-nums"
                            f" text-[{_AG_WASSER_FLOW}] dark:text-[{_DK.WASSER_FLOW}]",
                        )
                        Muted(
                            "Pegelstand",
                            css_class=f"text-[10px] uppercase tracking-[0.15em]"
                            f" text-[{_AG_TXT_PRIMARY}]/50 dark:text-[{_DK.TXT_PRIMARY}]/50",
                        )
                        if threshold is not None:
                            Muted(
                                f"Schwelle {threshold:.0f} m³/s",
                                css_class=f"text-[10px] text-[{_AG_TXT_PRIMARY}]/40 dark:text-[{_DK.TXT_PRIMARY}]/40",
                            )
        """

        # Full 5-level scale
        Separator(css_class="my-0.5")
        Text(
            t("section_bafu_levels", lang),
            css_class=f"text-[10px] uppercase tracking-[0.2em]"
            f" text-[{_AG_TXT_PRIMARY}]/70 dark:text-[{_DK.TXT_PRIMARY}]/85 text-center",
        )
        with Column(gap=0):
            for lvl, _lbl, color, color_dk, _swim_guidance, _desc in _BAFU_LEVELS:
                is_current = lvl == level
                lvl_text = _text_color(lvl, color)
                lvl_label = t(f"bafu_{lvl}_label", lang)
                lvl_guidance = t(f"bafu_{lvl}_guidance", lang)
                with Card(
                    css_class=(
                        f"{_AG_RADIUS} border-l-[3px] border-l-[{color}] dark:border-l-[{color_dk}]"
                        + (
                            f" shadow-sm bg-[{color}]/10 dark:bg-[{color_dk}]/15"
                            if is_current
                            else ""
                        )
                    )
                ):
                    with CardContent(css_class="py-1.5 px-2"):
                        with Row(css_class="items-center gap-2"):
                            Text(
                                str(lvl),
                                css_class=f"text-sm font-black text-[{lvl_text}] dark:text-[{color_dk}]"
                                " w-4 text-center flex-shrink-0",
                            )
                            Text(
                                lvl_label
                                + (
                                    f" {t('label_current_marker', lang)}"
                                    if is_current
                                    else ""
                                ),
                                css_class=(
                                    f"text-xs font-bold text-[{lvl_text}] dark:text-[{color_dk}]"
                                    if is_current
                                    else f"text-xs font-semibold"
                                    f" text-[{_AG_TXT_PRIMARY}] dark:text-[{_DK.TXT_PRIMARY}]"
                                ),
                            )
                            Muted(
                                lvl_guidance,
                                css_class=f"text-[10px] text-[{_AG_TXT_PRIMARY}]/80 dark:text-[{_DK.TXT_PRIMARY}]/90 ml-auto text-right",
                            )

    return PrefabApp(
        view=view,
        state={
            "city": city,
            "level": level,
            "flow": flow,
            "height": height,
        },
        css=[_FONT_CSS],
        on_mount=_FONT_INJECTION_ON_MOUNT,
    )
