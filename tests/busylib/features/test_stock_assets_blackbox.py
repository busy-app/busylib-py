"""
Black-box tests for `busylib.features.stock_assets`, written from the spec.

They exercise only the public surface: `STOCK_ASSET_VERSIONS`,
`minimum_version`, `stock_asset_available` and `pick_stock_path`.
The minimum version of a table entry is read from the table itself,
so the tests follow the table instead of restating its numbers.
"""

from __future__ import annotations

import inspect
import io
import tokenize

import pytest

import busylib.features
from busylib import versioning
from busylib.features import stock_assets

INDICATOR_BUSY = "animations/indicator_busy_72x16.anim"
FLOW = "animations/flow_72x16.anim"
NOT_IN_TABLE = "animations/not_in_the_table_72x16.anim"
DOCUMENTED_MINIMUM = "29.2.0"

SAME_FILE_OTHER_PREFIX = [
    "shared/animations/indicator_busy_72x16.anim",
    "busy/animations/indicator_busy_72x16.anim",
    "/ext/assets/shared/animations/indicator_busy_72x16.anim",
    "indicator_busy_72x16.anim",
]

OTHER_FILE_NAMES = [
    "animations/indicator_busy_72x16.png",
    "animations/indicator_busy_72x16.anim.bak",
    "animations/xindicator_busy_72x16.anim",
    "animations/indicator_busy_72x16",
    "indicator_busy_72x16.anim/other.anim",
]

UNPARSABLE_VERSIONS = ["", "garbage", "v29.2.0", "29", "latest", " "]


def table_minimum() -> str:
    """
    The minimum version the table records for `indicator_busy`.

    Reading it here keeps every test bound to the table,
    so a corrected entry moves the tests with it.
    """
    return stock_assets.STOCK_ASSET_VERSIONS[INDICATOR_BUSY]


# Criterion 4 of the scope: public API and re-exports.


@pytest.mark.parametrize(
    "name",
    [
        "STOCK_ASSET_VERSIONS",
        "minimum_version",
        "stock_asset_available",
        "pick_stock_path",
    ],
)
def test_public_name_exists_in_module(name: str) -> None:
    """
    Every name the spec lists lives in `busylib.features.stock_assets`.
    """
    assert hasattr(stock_assets, name)


def test_module_is_reexported_from_features() -> None:
    """
    The module itself is reachable as `busylib.features.stock_assets`.
    """
    assert busylib.features.stock_assets is stock_assets


@pytest.mark.parametrize(
    "name",
    [
        "STOCK_ASSET_VERSIONS",
        "stock_asset_available",
        "pick_stock_path",
    ],
)
def test_names_reexported_from_features(name: str) -> None:
    """
    The public names are re-exported from `busylib.features` as the same objects.
    """
    assert getattr(busylib.features, name) is getattr(stock_assets, name)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Spec ambiguity: the addendum lists minimum_version among the public API "
        "'re-exported from busylib.features', but the package does not re-export it."
    ),
)
def test_minimum_version_reexported_from_features() -> None:
    """
    `minimum_version` is listed with the other public names in the spec addendum.
    """
    assert busylib.features.minimum_version is stock_assets.minimum_version  # type: ignore[attr-defined]


# Criterion 6: the table holds the number, behaviour follows the table.


def test_table_is_a_str_to_str_dict() -> None:
    """
    `STOCK_ASSET_VERSIONS` is a `dict[str, str]`.
    """
    table = stock_assets.STOCK_ASSET_VERSIONS
    assert isinstance(table, dict)
    assert all(
        isinstance(key, str) and isinstance(value, str) for key, value in table.items()
    )


def test_table_keys_use_the_animations_form() -> None:
    """
    Keys are written in the form passed to draw/play, not with `shared/`.
    """
    assert all(
        not key.startswith("shared/") for key in stock_assets.STOCK_ASSET_VERSIONS
    )


def test_table_records_documented_indicator_busy_minimum() -> None:
    """
    The first entry is `indicator_busy` at the documented 29.2.0.
    """
    assert stock_assets.STOCK_ASSET_VERSIONS[INDICATOR_BUSY] == DOCUMENTED_MINIMUM


def test_table_is_the_only_code_holding_the_number() -> None:
    """
    `29.2.0` appears as a string literal in the module exactly once - the table.

    Comments and docstrings may mention it; code may not repeat it.
    """
    source = inspect.getsource(stock_assets)
    literals = [
        token.string
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.STRING and DOCUMENTED_MINIMUM in token.string
    ]
    exact_literals = [
        literal for literal in literals if literal.strip("\"'") == DOCUMENTED_MINIMUM
    ]
    assert len(exact_literals) == 1


def test_raising_the_table_minimum_changes_availability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A higher minimum in the table makes the old minimum unavailable.
    """
    monkeypatch.setitem(stock_assets.STOCK_ASSET_VERSIONS, INDICATOR_BUSY, "31.0.0")

    assert stock_assets.minimum_version(INDICATOR_BUSY) == "31.0.0"
    assert (
        stock_assets.stock_asset_available(INDICATOR_BUSY, device_api_version="29.2.0")
        is False
    )
    assert (
        stock_assets.stock_asset_available(INDICATOR_BUSY, device_api_version="30.9.0")
        is False
    )
    assert (
        stock_assets.stock_asset_available(INDICATOR_BUSY, device_api_version="31.0.0")
        is True
    )
    assert (
        stock_assets.pick_stock_path(INDICATOR_BUSY, FLOW, device_api_version="30.0.0")
        == FLOW
    )
    assert (
        stock_assets.pick_stock_path(INDICATOR_BUSY, FLOW, device_api_version="31.0.0")
        == INDICATOR_BUSY
    )


def test_lowering_the_table_minimum_changes_availability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A lower minimum in the table makes older firmware qualify.
    """
    monkeypatch.setitem(stock_assets.STOCK_ASSET_VERSIONS, INDICATOR_BUSY, "24.0.0")

    assert (
        stock_assets.stock_asset_available(INDICATOR_BUSY, device_api_version="27.5.0")
        is True
    )
    assert (
        stock_assets.pick_stock_path(INDICATOR_BUSY, FLOW, device_api_version="27.5.0")
        == INDICATOR_BUSY
    )


def test_new_table_entry_is_gated_by_file_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An entry added to the table gates its path, with any prefix.
    """
    monkeypatch.setitem(stock_assets.STOCK_ASSET_VERSIONS, FLOW, "29.5.0")
    shared_flow = "shared/animations/flow_72x16.anim"

    assert stock_assets.minimum_version(FLOW) == "29.5.0"
    assert stock_assets.minimum_version(shared_flow) == "29.5.0"
    assert (
        stock_assets.stock_asset_available(FLOW, device_api_version="29.4.0") is False
    )
    assert (
        stock_assets.stock_asset_available(shared_flow, device_api_version="29.4.0")
        is False
    )
    assert stock_assets.stock_asset_available(FLOW, device_api_version="29.5.0") is True
    assert stock_assets.stock_asset_available(FLOW, device_api_version=None) is None


def test_removed_table_entry_is_available_everywhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A path dropped from the table counts as present on all firmware.
    """
    monkeypatch.delitem(stock_assets.STOCK_ASSET_VERSIONS, INDICATOR_BUSY)

    assert stock_assets.minimum_version(INDICATOR_BUSY) is None
    assert (
        stock_assets.stock_asset_available(INDICATOR_BUSY, device_api_version="24.3.0")
        is True
    )
    assert (
        stock_assets.stock_asset_available(INDICATOR_BUSY, device_api_version=None)
        is True
    )
    assert (
        stock_assets.pick_stock_path(INDICATOR_BUSY, FLOW, device_api_version=None)
        == INDICATOR_BUSY
    )


# Criterion 2: choosing between indicator_busy and flow.


@pytest.mark.parametrize("version", ["29.2.0", "29.3.1", "30.0.0"])
def test_pick_indicator_busy_on_new_firmware(version: str) -> None:
    """
    Firmware at or past the minimum gets `indicator_busy`.
    """
    picked = stock_assets.pick_stock_path(
        INDICATOR_BUSY,
        FLOW,
        device_api_version=version,
    )
    assert picked == INDICATOR_BUSY


@pytest.mark.parametrize("version", ["29.1.0", "27.5.0", "24.3.0", None])
def test_pick_flow_on_old_or_unknown_firmware(version: str | None) -> None:
    """
    Older or unknown firmware falls back to `flow`.
    """
    picked = stock_assets.pick_stock_path(
        INDICATOR_BUSY,
        FLOW,
        device_api_version=version,
    )
    assert picked == FLOW


def test_pick_patch_level_does_not_matter() -> None:
    """
    Versions compare by major.minor, so 29.2.x qualifies and 29.1.x does not.
    """
    assert (
        stock_assets.pick_stock_path(INDICATOR_BUSY, FLOW, device_api_version="29.2.7")
        == INDICATOR_BUSY
    )
    assert (
        stock_assets.pick_stock_path(INDICATOR_BUSY, FLOW, device_api_version="29.1.99")
        == FLOW
    )


# Criterion 3: a path not in the table is always available.


@pytest.mark.parametrize(
    "version",
    [None, "24.3.0", "29.1.0", "29.2.0", "99.0.0", *UNPARSABLE_VERSIONS],
)
def test_pick_path_not_in_table_first_wins(version: str | None) -> None:
    """
    A first candidate absent from the table is returned at any version.
    """
    picked = stock_assets.pick_stock_path(
        NOT_IN_TABLE,
        INDICATOR_BUSY,
        FLOW,
        device_api_version=version,
    )
    assert picked == NOT_IN_TABLE


@pytest.mark.parametrize("version", [None, "24.3.0", "29.1.0"])
def test_pick_skips_gated_path_for_next_path_not_in_table(
    version: str | None,
) -> None:
    """
    The first available candidate wins, not necessarily the last one.
    """
    picked = stock_assets.pick_stock_path(
        INDICATOR_BUSY,
        NOT_IN_TABLE,
        FLOW,
        device_api_version=version,
    )
    assert picked == NOT_IN_TABLE


def test_pick_returns_last_even_when_it_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The last candidate is the caller's fallback and comes back unconditionally.
    """
    monkeypatch.setitem(stock_assets.STOCK_ASSET_VERSIONS, FLOW, "40.0.0")

    picked = stock_assets.pick_stock_path(
        INDICATOR_BUSY,
        FLOW,
        device_api_version="24.3.0",
    )
    assert picked == FLOW


# Criterion 4: one candidate, no candidates.


@pytest.mark.parametrize(
    "candidate",
    [INDICATOR_BUSY, FLOW, NOT_IN_TABLE, SAME_FILE_OTHER_PREFIX[0]],
)
@pytest.mark.parametrize(
    "version",
    [None, "24.3.0", "29.1.0", "29.2.0", "30.0.0", "garbage"],
)
def test_pick_single_candidate_returned_as_is(
    candidate: str,
    version: str | None,
) -> None:
    """
    A single candidate comes back unchanged whatever the version.
    """
    picked = stock_assets.pick_stock_path(candidate, device_api_version=version)
    assert picked == candidate


@pytest.mark.parametrize("version", [None, "29.2.0"])
def test_pick_without_candidates_raises_value_error(version: str | None) -> None:
    """
    Picking from nothing is a caller error.
    """
    with pytest.raises(ValueError):
        stock_assets.pick_stock_path(device_api_version=version)


# Criterion 5: stock_asset_available returns True / False / None.


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("24.3.0", False),
        ("27.5.0", False),
        ("29.1.0", False),
        ("29.1.9", False),
        ("29.2.0", True),
        ("29.2.5", True),
        ("29.3.1", True),
        ("30.0.0", True),
        (None, None),
    ],
)
def test_available_for_table_path(version: str | None, expected: bool | None) -> None:
    """
    A table path is available from its minimum, unknown when the version is.
    """
    available = stock_assets.stock_asset_available(
        INDICATOR_BUSY,
        device_api_version=version,
    )
    assert available is expected


@pytest.mark.parametrize(
    "version",
    [None, "24.3.0", "29.1.0", "29.2.0", "30.0.0", *UNPARSABLE_VERSIONS],
)
def test_available_for_path_not_in_table(version: str | None) -> None:
    """
    A path absent from the table is available on every firmware.
    """
    available = stock_assets.stock_asset_available(
        NOT_IN_TABLE,
        device_api_version=version,
    )
    assert available is True


@pytest.mark.parametrize(
    "version",
    [None, *UNPARSABLE_VERSIONS, "24.3.0", "29.1.0", "29.2.0", "30.0.0"],
)
def test_available_matches_versioning_at_least(version: str | None) -> None:
    """
    For table paths the answer is exactly what `versioning.at_least` gives.
    """
    expected = versioning.at_least(version, table_minimum())
    available = stock_assets.stock_asset_available(
        INDICATOR_BUSY,
        device_api_version=version,
    )
    assert available is expected


@pytest.mark.parametrize("version", UNPARSABLE_VERSIONS)
def test_unparsable_version_is_unknown_and_picks_fallback(version: str) -> None:
    """
    An unparsable version is treated like an unknown one: `None` and the fallback.
    """
    assert (
        stock_assets.stock_asset_available(INDICATOR_BUSY, device_api_version=version)
        is None
    )
    assert (
        stock_assets.pick_stock_path(INDICATOR_BUSY, FLOW, device_api_version=version)
        == FLOW
    )


# Criterion 8: matching by file name.


@pytest.mark.parametrize("path", SAME_FILE_OTHER_PREFIX)
@pytest.mark.parametrize(
    ("version", "expected"),
    [("29.1.0", False), ("29.2.0", True), (None, None)],
)
def test_other_prefix_same_file_behaves_like_entry(
    path: str,
    version: str | None,
    expected: bool | None,
) -> None:
    """
    Any prefix in front of the same file name hits the same table entry.
    """
    available = stock_assets.stock_asset_available(path, device_api_version=version)
    assert available is expected


@pytest.mark.parametrize("path", SAME_FILE_OTHER_PREFIX)
def test_pick_treats_other_prefix_as_entry(path: str) -> None:
    """
    `pick_stock_path` gates a prefixed path the same way, and returns it verbatim.
    """
    assert pick_two(path, "29.1.0") == FLOW
    assert pick_two(path, None) == FLOW
    assert pick_two(path, "29.2.0") == path


def pick_two(first: str, version: str | None) -> str:
    """
    Pick between `first` and `flow` at `version`.
    """
    return stock_assets.pick_stock_path(first, FLOW, device_api_version=version)


@pytest.mark.parametrize("path", OTHER_FILE_NAMES)
@pytest.mark.parametrize("version", [None, "24.3.0", "29.1.0"])
def test_other_file_name_is_not_in_table(path: str, version: str | None) -> None:
    """
    A different file name is not the table entry, even if it looks close.
    """
    available = stock_assets.stock_asset_available(path, device_api_version=version)
    assert available is True


# Criterion 9: minimum_version.


@pytest.mark.parametrize("path", [INDICATOR_BUSY, *SAME_FILE_OTHER_PREFIX])
def test_minimum_version_for_entry(path: str) -> None:
    """
    The entry's minimum comes back for any prefix of its file name.
    """
    assert stock_assets.minimum_version(path) == DOCUMENTED_MINIMUM
    assert stock_assets.minimum_version(path) == table_minimum()


@pytest.mark.parametrize("path", [NOT_IN_TABLE, FLOW, "", *OTHER_FILE_NAMES])
def test_minimum_version_for_other_paths(path: str) -> None:
    """
    Paths not in the table have no minimum.
    """
    assert stock_assets.minimum_version(path) is None


# Criterion 10: device_api_version is required and keyword-only.


@pytest.mark.parametrize(
    "func",
    [stock_assets.stock_asset_available, stock_assets.pick_stock_path],
)
def test_device_api_version_is_keyword_only_without_default(func: object) -> None:
    """
    The signature makes the version keyword-only with no default.
    """
    assert callable(func)
    parameter = inspect.signature(func).parameters["device_api_version"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is inspect.Parameter.empty


def test_available_without_version_raises_type_error() -> None:
    """
    Forgetting the version is a `TypeError`, not a silent default.
    """
    with pytest.raises(TypeError):
        stock_assets.stock_asset_available(INDICATOR_BUSY)  # type: ignore[call-arg]


def test_available_with_positional_version_raises_type_error() -> None:
    """
    The version cannot be passed positionally.
    """
    with pytest.raises(TypeError):
        stock_assets.stock_asset_available(INDICATOR_BUSY, "29.2.0")  # type: ignore[misc]


@pytest.mark.parametrize(
    "candidates",
    [(), (FLOW,), (INDICATOR_BUSY, FLOW)],
)
def test_pick_without_version_raises_type_error(candidates: tuple[str, ...]) -> None:
    """
    `pick_stock_path` without the version is a `TypeError`, whatever the candidates.
    """
    with pytest.raises(TypeError):
        stock_assets.pick_stock_path(*candidates)  # type: ignore[call-arg]


# Criterion 7: the module docstring relates it to `features/assets.py`.


def test_module_docstring_explains_relation_to_assets() -> None:
    """
    The docstring contrasts what firmware ships with what one bar holds.
    """
    doc = stock_assets.__doc__ or ""
    lowered = doc.lower()
    mentions_assets_module = any(
        marker in doc
        for marker in (
            "`assets`",
            "features/assets",
            "features.assets",
            "discover_assets",
        )
    )
    assert mentions_assets_module
    assert "firmware" in lowered
    assert "ship" in lowered
    assert "bar" in lowered
