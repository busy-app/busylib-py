"""
Choosing a stock asset by the API version a bar reports.
"""

from __future__ import annotations

import pytest

from busylib.features import stock_assets

INDICATOR = "animations/indicator_busy_72x16.anim"
FLOW = "animations/flow_72x16.anim"
INDICATOR_SINCE = stock_assets.STOCK_ASSET_VERSIONS[INDICATOR]


@pytest.mark.parametrize("version", [INDICATOR_SINCE, "29.3.1", "30.0.0"])
def test_newer_bar_gets_the_preferred_asset(version: str) -> None:
    """
    From the listed version on, the first candidate wins.
    """
    picked = stock_assets.pick_stock_path(INDICATOR, FLOW, device_api_version=version)

    assert picked == INDICATOR


@pytest.mark.parametrize("version", ["29.1.0", "27.5.0", "24.3.0", None, "garbage"])
def test_older_or_unknown_bar_gets_the_fallback(version: str | None) -> None:
    """
    Below the listed version, or when it cannot be told, the fallback is drawn.
    """
    picked = stock_assets.pick_stock_path(INDICATOR, FLOW, device_api_version=version)

    assert picked == FLOW


def test_folder_prefix_does_not_hide_a_listed_asset() -> None:
    """
    The firmware resolves by file name, so the full-tree form is listed too.
    """
    available = stock_assets.stock_asset_available(
        "shared/animations/indicator_busy_72x16.anim",
        device_api_version="29.1.0",
    )

    assert available is False


def test_unlisted_asset_is_always_available() -> None:
    """
    An asset nobody listed is on every supported firmware.
    """
    assert stock_assets.stock_asset_available(FLOW, device_api_version=None) is True
    assert (
        stock_assets.pick_stock_path(FLOW, INDICATOR, device_api_version=None) == FLOW
    )


def test_no_candidates_is_an_error() -> None:
    """
    There is no fallback to return from an empty list.
    """
    with pytest.raises(ValueError):
        stock_assets.pick_stock_path(device_api_version="29.2.0")
