"""
Which firmware API version a stock asset needs.

The firmware adds stock assets and moves them between releases, and a
`stock_path` that names a file the bar does not have draws nothing - no
error, just an empty panel. A caller drawing on many bars at once, on
whatever firmware each happens to run, needs to know which of its
candidate assets a given bar is sure to have.

This is not the same question `assets` answers. `assets.discover_assets`
reads what one particular bar holds right now, which no list written down
can know. This module records what the firmware ships, starting from
which API version - so it can be answered from the version alone, without
asking the bar, for a fleet that is never asked file by file.

The axis is the OpenAPI version the bar reports, like the rest of
`versioning`, not the firmware release number: every release so far has
raised it.

The firmware resolves a `stock_path` by its file name alone - it keeps
what follows the last `/` and looks it up in its own shared folder for
that kind. So `animations/x.anim` and `shared/animations/x.anim` name the
same file, and both are matched against the table here.
"""

from __future__ import annotations

from .. import versioning

# Stock assets that appeared or moved, keyed by the `stock_path` a draw or
# a play passes, with the minimum API version they are found from.
# Anything not listed is on every firmware this library supports.
#
# A value is `info.version` of
# `applications/services/web_server/openapi/openapi.yaml`
# at the first firmware release tag in which the file sits where this
# `stock_path` finds it.
# Until a release carries it, the value is the `dev` version when the
# firmware change merged - marked below, to be checked against the tag.
STOCK_ASSET_VERSIONS: dict[str, str] = {
    # Moved from busy/animations to shared/animations by busybar-firmware
    # #1242 (FW-1319); release 1.6.2 and release-candidate (both 29.1.0)
    # still lack it.
    # Taken from dev - check against the first release tag that carries it.
    "animations/indicator_busy_72x16.anim": "29.2.0",
}


def _file_name(stock_path: str) -> str:
    """
    The part of a `stock_path` the firmware actually resolves.

    Everything up to the last `/` is dropped by the firmware, so two paths
    with the same file name are the same stock asset.
    """
    return stock_path.rpartition("/")[2]


def minimum_version(stock_path: str) -> str | None:
    """
    The API version a stock asset is found from, or None if it is not listed.

    Looks the path up by file name, so any folder prefix the caller uses -
    `animations/`, `shared/animations/` - finds the same entry.
    None means the asset is on every supported firmware.
    """
    file_name = _file_name(stock_path)
    return next(
        (
            version
            for listed, version in STOCK_ASSET_VERSIONS.items()
            if _file_name(listed) == file_name
        ),
        None,
    )


def stock_asset_available(
    stock_path: str,
    *,
    device_api_version: str | None,
) -> bool | None:
    """
    Whether a bar on this API version is known to have a stock asset.

    An asset not in `STOCK_ASSET_VERSIONS` is always available.
    For a listed one this is `versioning.at_least` against its minimum,
    with the same three answers: None when the bar's version is unknown
    or cannot be parsed, which callers must treat as "cannot tell".
    """
    minimum = minimum_version(stock_path)
    if minimum is None:
        return True
    return versioning.at_least(device_api_version, minimum)


def pick_stock_path(
    *candidates: str,
    device_api_version: str | None,
) -> str:
    """
    The first candidate the bar is known to have, or the last one.

    Candidates go from most to least preferred, and the last is the
    caller's fallback: it is returned whatever the version says.
    "Cannot tell" counts as not available - an older animation is better
    than an empty panel on a bar whose version was never read.
    Raises ValueError when there is nothing to pick from.
    """
    if not candidates:
        raise ValueError("pick_stock_path needs at least one candidate")
    *preferred, fallback = candidates
    for candidate in preferred:
        available = stock_asset_available(
            candidate,
            device_api_version=device_api_version,
        )
        if available is True:
            return candidate
    return fallback
