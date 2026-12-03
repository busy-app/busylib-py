from __future__ import annotations

import base64
import binascii
import logging
import re
from collections.abc import Sequence
from typing import Any, Literal, cast

from typing_extensions import Unpack

from .. import display, exceptions, types
from ..frames import Frame
from .base import AsyncClientBase, RequestKwargs, SyncClientBase

logger = logging.getLogger(__name__)


def _deletion_payload(element_ids: Sequence[str] | None) -> dict[str, Any] | None:
    """
    The body DELETE /api/display/draw takes, or nothing for "all of it".

    The firmware reads an absent `element_ids` as every element, so an
    empty list has to stay absent too - sending one would ask the device
    to delete nothing and look like a no-op bug.
    """
    return {"element_ids": list(element_ids)} if element_ids else None


DISPLAY_DRAW_PATH = "/api/display/draw"
_EMOJI_AND_SYMBOLS_PATTERN = re.compile(
    "[\U0001f300-\U0001faff\u2600-\u27bf\u200d\ufe0f]",
)
_CONTROL_PATTERN = re.compile(r"[\x00-\x1F\x7F]")
_WHITESPACE_PATTERN = re.compile(r"\s+")
_SANITIZE_LOG_TEXT_LIMIT = 80


def _decode_frame_bytes(data: bytes, display_id: int) -> bytes | None:
    """
    Decode the `/api/screen` HTTP response into RGB bytes.

    The endpoint's `Content-Type: image/bmp` header is misleading: the body
    is base64-encoded (via mongoose's `mg_print_base64`), uncompressed
    framebuffer bytes with no real BMP header, three bytes per pixel for the
    front display and L4-packed (2 pixels/byte) for the back display. The
    device orders those three bytes as BGR; they are returned as RGB. Returns
    None if the payload cannot be decoded or its size doesn't match.
    """
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return None

    pixel_format = display.GREY4_FORMAT if display_id == 1 else display.COLOUR_FORMAT
    try:
        decoded = display.decode_frame_data("PLAIN", pixel_format, raw)
    except ValueError:
        return None

    spec = display.get_display_spec(display_id)
    if len(decoded) != spec.width * spec.height * 3:
        return None
    return decoded


def _frame_excerpt(data: bytes, spec: display.DisplaySpec) -> str:
    """
    Describe an undecodable frame payload for the raised protocol error.
    """
    return (
        f"{len(data)} bytes for the {spec.name.value} display "
        f"({spec.width}x{spec.height}); expected base64-encoded "
        f"{'L4-packed' if spec.index == 1 else 'BGR888'} framebuffer data"
    )


def _sanitize_text_value(value: str) -> str:
    """
    Sanitize display text for firmware-safe rendering.
    """
    without_emoji = _EMOJI_AND_SYMBOLS_PATTERN.sub("", value)
    without_controls = _CONTROL_PATTERN.sub("", without_emoji)
    return _WHITESPACE_PATTERN.sub(" ", without_controls).strip()


def _truncate_log_text(value: str) -> str:
    """
    Shorten sanitized text samples for compact warning logs.
    """
    if len(value) <= _SANITIZE_LOG_TEXT_LIMIT:
        return value
    return f"{value[:_SANITIZE_LOG_TEXT_LIMIT]}..."


def _sanitize_display_payload_text(payload: dict[str, Any]) -> None:
    """
    Sanitize text elements in-place and log each changed element.
    """
    for element in payload.get("elements", []):
        if not isinstance(element, dict):
            continue
        if element.get("type") != "text":
            continue
        text = element.get("text")
        if isinstance(text, str):
            sanitized = _sanitize_text_value(text)
            if sanitized != text:
                logger.warning(
                    "Sanitized display text element_id=%s display=%s text_before=%r text_after=%r",
                    element.get("id", "?"),
                    element.get("display", types.DisplayName.FRONT.value),
                    _truncate_log_text(text),
                    _truncate_log_text(sanitized),
                )
            element["text"] = sanitized


ClearBeforeDraw = bool | Literal["application", "all"]
"""
How to clear the screen before a draw.

``False`` draws on top of what is on screen. ``"all"`` (and ``True``, kept for
compatibility) wipes the whole screen whoever owns it. ``"application"`` wipes
only what the drawing application put there.
"""

_NOT_OWNER_MARKER = "not displaying anything"


def _resolve_clear_mode(value: ClearBeforeDraw) -> Literal["application", "all"] | None:
    """
    Normalize ``clear_before_draw`` into ``None``, ``"application"`` or ``"all"``.
    """
    if value is False:
        return None
    if value is True or value == "all":
        return "all"
    if value == "application":
        return "application"
    raise ValueError(
        f"clear_before_draw must be a bool, 'application' or 'all', got {value!r}"
    )


def _is_not_owner_error(error: exceptions.BusyBarAPIError) -> bool:
    """
    Tell the firmware's "this application is not displaying anything" reply apart.

    A scoped clear gets it when the screen belongs to another application,
    so there is nothing of ours to remove.
    """
    payload = error.payload
    message = payload.get("error") if isinstance(payload, dict) else None
    return (
        error.status_code == 400
        and isinstance(message, str)
        and _NOT_OWNER_MARKER in message
    )


def _clear_request_kwargs(
    mode: Literal["application", "all"],
    model: types.DisplayElements,
    request_kwargs: RequestKwargs,
) -> RequestKwargs:
    """
    Build the kwargs for the clear request of the given mode.
    """
    kwargs = cast(RequestKwargs, dict(request_kwargs))
    if mode == "all":
        kwargs.pop("application_name", None)
    else:
        kwargs["application_name"] = (
            request_kwargs.get("application_name") or model.application_name
        )
    return kwargs


class DisplayMixin(SyncClientBase):
    """
    Display drawing, brightness control, and screen capture helpers.
    """

    def display_draw(
        self,
        display_data: types.DisplayElements | dict[str, Any],
        *,
        clear_before_draw: ClearBeforeDraw = False,
        sanitize_text: bool = False,
        **request_kwargs: Unpack[RequestKwargs],
    ) -> types.SuccessResponse:
        """
        Draw elements on the display.

        ``clear_before_draw`` picks what is wiped first: ``False`` nothing,
        ``"all"`` (or ``True``) the whole screen, ``"application"`` only what
        this application drew, so other applications' content survives.
        """
        logger.info(
            "display_draw application_name=%s clear_before_draw=%s",
            display_data.application_name
            if isinstance(display_data, types.DisplayElements)
            else display_data.get("application_name"),
            clear_before_draw,
        )
        model = (
            display_data
            if isinstance(display_data, types.DisplayElements)
            else types.DisplayElements.model_validate(display_data)
        )
        override_name = request_kwargs.get("application_name")
        if override_name and override_name != model.application_name:
            logger.warning(
                "display_draw application_name override payload=%s request=%s",
                model.application_name,
                override_name,
            )
        clear_mode = _resolve_clear_mode(clear_before_draw)
        if clear_mode is not None:
            clear_request_kwargs = _clear_request_kwargs(
                clear_mode, model, request_kwargs
            )
            try:
                self.display_clear(**clear_request_kwargs)
            except exceptions.BusyBarAPIError as exc:
                if clear_mode != "application" or not _is_not_owner_error(exc):
                    raise
        payload = model.model_dump(exclude_none=True)
        if sanitize_text:
            _sanitize_display_payload_text(payload)
        self._warn_if_out_of_bounds(payload["elements"])
        data = self._request(
            "POST",
            DISPLAY_DRAW_PATH,
            json_payload=payload,
            **request_kwargs,
        )
        return types.SuccessResponse.model_validate(data)

    def display(
        self,
        display_data: types.DisplayElements | dict[str, Any],
        *,
        clear_before_draw: ClearBeforeDraw = False,
        sanitize_text: bool = False,
        audio_payload: types.AudioPlayRequest | dict[str, Any] | None = None,
        **request_kwargs: Unpack[RequestKwargs],
    ) -> types.SuccessResponse:
        """
        Render display content and optionally play audio after draw.

        Operations are sequential, not atomic: clear may succeed before draw
        fails, and audio failure may occur after display content is visible.
        Exceptions include the failed endpoint path for diagnostics.
        """
        model = (
            display_data
            if isinstance(display_data, types.DisplayElements)
            else types.DisplayElements.model_validate(display_data)
        )
        response = self.display_draw(
            model,
            clear_before_draw=clear_before_draw,
            sanitize_text=sanitize_text,
            **request_kwargs,
        )
        if audio_payload:
            audio_play = getattr(self, "audio_play", None)
            if audio_play is None:
                raise TypeError("display audio_payload requires AudioMixin.audio_play")
            audio_play(
                payload=audio_payload,
                **request_kwargs,
            )
        return response

    def _warn_if_out_of_bounds(self, elements: list[dict[str, Any]]) -> None:
        for element in elements:
            display_name = element.get("display", types.DisplayName.FRONT.value)
            spec = display.get_display_spec(display_name)
            x = element.get("x")
            y = element.get("y")
            width = element.get("width")
            if x is not None and x >= spec.width:
                logger.warning(
                    "Element %s x=%s exceeds %s width=%s",
                    element.get("id", "?"),
                    x,
                    spec.name.value,
                    spec.width,
                )
            if y is not None and y >= spec.height:
                logger.warning(
                    "Element %s y=%s exceeds %s height=%s",
                    element.get("id", "?"),
                    y,
                    spec.name.value,
                    spec.height,
                )
            if width is not None and x is not None and (x + width) > spec.width:
                logger.warning(
                    "Element %s x+width=%s exceeds %s width=%s",
                    element.get("id", "?"),
                    x + width,
                    spec.name.value,
                    spec.width,
                )

    def display_clear(
        self,
        *,
        element_ids: Sequence[str] | None = None,
        **request_kwargs: Unpack[RequestKwargs],
    ) -> types.SuccessResponse:
        """
        Clear display content through DELETE /api/display/draw.

        Without `element_ids` this removes everything the application drew.
        With them, only those elements go - which is how a drawing built
        from several pieces loses one of them without being redrawn whole.

        While a BUSY or CUSTOM session holds the screen, clearing on behalf
        of an application is refused with `409` and nothing is cleared
        (firmware 28.0+). Clearing without `application_name` still works.

        Uses API-like naming for callers that mirror firmware endpoints.
        """
        logger.info(
            "display_clear application_name=%s element_ids=%s",
            request_kwargs.get("application_name"),
            "all" if element_ids is None else len(element_ids),
        )
        data = self._request(
            "DELETE",
            DISPLAY_DRAW_PATH,
            json_payload=_deletion_payload(element_ids),
            **request_kwargs,
        )
        return types.SuccessResponse.model_validate(data)

    def display_brightness(self) -> types.DisplayBrightnessInfo:
        logger.info("display_brightness")
        data = self._request("GET", "/api/display/brightness")
        return types.DisplayBrightnessInfo.model_validate(data)

    def display_brightness_set(
        self,
        value: types.BrightnessValue,
    ) -> types.SuccessResponse:
        logger.info("display_brightness_set value=%s", value)
        model = types.DisplayBrightnessUpdate(value=value)
        payload = model.model_dump(exclude_none=True)
        data = self._request(
            "POST",
            "/api/display/brightness",
            params=payload or None,
        )
        return types.SuccessResponse.model_validate(data)

    def screen(self, display_id: display.DisplaySpecLike) -> bytes:
        """
        Fetch a single display frame via GET /api/screen.

        Returns RGB bytes, three per pixel: 3456 for the front display
        (72x16) and 38400 for the back (160x80, sent L4-packed and expanded
        to grey triples here). The device sends colour as BGR and it is
        swapped on the way out.

        The response body is base64-encoded, uncompressed framebuffer bytes
        (the `Content-Type: image/bmp` header is misleading, there is no
        real BMP header).
        """
        logger.info("screen display=%s", display_id)
        target = display.get_display_spec(display_id)
        raw = self._request(
            "GET",
            "/api/screen",
            params={"display": target.index},
            expect_bytes=True,
        )
        if not isinstance(raw, (bytes, bytearray)):
            raise TypeError("Expected bytes response for screen frame")
        data = bytes(raw)
        decoded = _decode_frame_bytes(data, target.index)
        if decoded is None:
            raise exceptions.BusyBarProtocolError(
                "Could not decode the screen frame",
                method="GET",
                path="/api/screen",
                response_excerpt=_frame_excerpt(data, target),
            )
        return decoded

    def frame(self, display_id: display.DisplaySpecLike) -> Frame:
        """
        Fetch a display frame as a `Frame` via GET /api/screen.

        The same bytes as `screen()`, with the geometry and the display
        attached, so callers can read pixels, rows or a PNG without tracking
        the layout themselves.
        """
        return Frame.from_screen(self.screen(display_id), display_id)


class AsyncDisplayMixin(AsyncClientBase):
    """
    Async display drawing, brightness control, and screen capture helpers.
    """

    async def display_draw(
        self,
        display_data: types.DisplayElements | dict[str, Any],
        *,
        clear_before_draw: ClearBeforeDraw = False,
        sanitize_text: bool = False,
        **request_kwargs: Unpack[RequestKwargs],
    ) -> types.SuccessResponse:
        """
        Draw elements on the display (async).

        ``clear_before_draw`` picks what is wiped first: ``False`` nothing,
        ``"all"`` (or ``True``) the whole screen, ``"application"`` only what
        this application drew, so other applications' content survives.
        """
        logger.info(
            "async display_draw application_name=%s clear_before_draw=%s",
            display_data.application_name
            if isinstance(display_data, types.DisplayElements)
            else display_data.get("application_name"),
            clear_before_draw,
        )
        model = (
            display_data
            if isinstance(display_data, types.DisplayElements)
            else types.DisplayElements.model_validate(display_data)
        )
        override_name = request_kwargs.get("application_name")
        if override_name and override_name != model.application_name:
            logger.warning(
                "async display_draw application_name override payload=%s request=%s",
                model.application_name,
                override_name,
            )
        clear_mode = _resolve_clear_mode(clear_before_draw)
        if clear_mode is not None:
            clear_request_kwargs = _clear_request_kwargs(
                clear_mode, model, request_kwargs
            )
            try:
                await self.display_clear(**clear_request_kwargs)
            except exceptions.BusyBarAPIError as exc:
                if clear_mode != "application" or not _is_not_owner_error(exc):
                    raise
        payload = model.model_dump(exclude_none=True)
        if sanitize_text:
            _sanitize_display_payload_text(payload)
        self._warn_if_out_of_bounds(payload["elements"])
        data = await self._request(
            "POST",
            DISPLAY_DRAW_PATH,
            json_payload=payload,
            **request_kwargs,
        )
        return types.SuccessResponse.model_validate(data)

    async def display(
        self,
        display_data: types.DisplayElements | dict[str, Any],
        *,
        clear_before_draw: ClearBeforeDraw = False,
        sanitize_text: bool = False,
        audio_payload: types.AudioPlayRequest | dict[str, Any] | None = None,
        **request_kwargs: Unpack[RequestKwargs],
    ) -> types.SuccessResponse:
        """
        Render display content and optionally play audio after draw.

        Operations are sequential, not atomic: clear may succeed before draw
        fails, and audio failure may occur after display content is visible.
        Exceptions include the failed endpoint path for diagnostics.
        """
        model = (
            display_data
            if isinstance(display_data, types.DisplayElements)
            else types.DisplayElements.model_validate(display_data)
        )
        response = await self.display_draw(
            model,
            clear_before_draw=clear_before_draw,
            sanitize_text=sanitize_text,
            **request_kwargs,
        )
        if audio_payload:
            audio_play = getattr(self, "audio_play", None)
            if audio_play is None:
                raise TypeError(
                    "display audio_payload requires AsyncAudioMixin.audio_play"
                )
            await audio_play(
                payload=audio_payload,
                **request_kwargs,
            )
        return response

    def _warn_if_out_of_bounds(self, elements: list[dict[str, Any]]) -> None:
        for element in elements:
            display_name = element.get("display", types.DisplayName.FRONT.value)
            spec = display.get_display_spec(display_name)
            x = element.get("x")
            y = element.get("y")
            width = element.get("width")
            if x is not None and x >= spec.width:
                logger.warning(
                    "Element %s x=%s exceeds %s width=%s",
                    element.get("id", "?"),
                    x,
                    spec.name.value,
                    spec.width,
                )
            if y is not None and y >= spec.height:
                logger.warning(
                    "Element %s y=%s exceeds %s height=%s",
                    element.get("id", "?"),
                    y,
                    spec.name.value,
                    spec.height,
                )
            if width is not None and x is not None and (x + width) > spec.width:
                logger.warning(
                    "Element %s x+width=%s exceeds %s width=%s",
                    element.get("id", "?"),
                    x + width,
                    spec.name.value,
                    spec.width,
                )

    async def display_clear(
        self,
        *,
        element_ids: Sequence[str] | None = None,
        **request_kwargs: Unpack[RequestKwargs],
    ) -> types.SuccessResponse:
        """
        Clear display content through async DELETE /api/display/draw.

        Without `element_ids` this removes everything the application drew.
        With them, only those elements go - which is how a drawing built
        from several pieces loses one of them without being redrawn whole.

        While a BUSY or CUSTOM session holds the screen, clearing on behalf
        of an application is refused with `409` and nothing is cleared
        (firmware 28.0+). Clearing without `application_name` still works.

        Uses API-like naming for callers that mirror firmware endpoints.
        """
        logger.info(
            "async display_clear application_name=%s element_ids=%s",
            request_kwargs.get("application_name"),
            "all" if element_ids is None else len(element_ids),
        )
        data = await self._request(
            "DELETE",
            DISPLAY_DRAW_PATH,
            json_payload=_deletion_payload(element_ids),
            **request_kwargs,
        )
        return types.SuccessResponse.model_validate(data)

    async def display_brightness(self) -> types.DisplayBrightnessInfo:
        logger.info("async display_brightness")
        data = await self._request("GET", "/api/display/brightness")
        return types.DisplayBrightnessInfo.model_validate(data)

    async def display_brightness_set(
        self,
        value: types.BrightnessValue,
    ) -> types.SuccessResponse:
        logger.info("async display_brightness_set value=%s", value)
        model = types.DisplayBrightnessUpdate(value=value)
        payload = model.model_dump(exclude_none=True)
        data = await self._request(
            "POST",
            "/api/display/brightness",
            params=payload or None,
        )
        return types.SuccessResponse.model_validate(data)

    async def screen(self, display_id: display.DisplaySpecLike) -> bytes:
        """
        Fetch a single display frame via GET /api/screen.

        Returns RGB bytes, three per pixel: 3456 for the front display
        (72x16) and 38400 for the back (160x80, sent L4-packed and expanded
        to grey triples here). The device sends colour as BGR and it is
        swapped on the way out.

        The response body is base64-encoded, uncompressed framebuffer bytes
        (the `Content-Type: image/bmp` header is misleading, there is no
        real BMP header).
        """
        logger.info("async screen display=%s", display_id)
        target = display.get_display_spec(display_id)
        raw = await self._request(
            "GET",
            "/api/screen",
            params={"display": target.index},
            expect_bytes=True,
        )
        if not isinstance(raw, (bytes, bytearray)):
            raise TypeError("Expected bytes response for screen frame")
        data = bytes(raw)
        decoded = _decode_frame_bytes(data, target.index)
        if decoded is None:
            raise exceptions.BusyBarProtocolError(
                "Could not decode the screen frame",
                method="GET",
                path="/api/screen",
                response_excerpt=_frame_excerpt(data, target),
            )
        return decoded

    async def frame(self, display_id: display.DisplaySpecLike) -> Frame:
        """
        Fetch a display frame as a `Frame` via GET /api/screen.

        The same bytes as `screen()`, with the geometry and the display
        attached, so callers can read pixels, rows or a PNG without tracking
        the layout themselves.
        """
        return Frame.from_screen(await self.screen(display_id), display_id)
