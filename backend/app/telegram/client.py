"""A small Telegram Bot API client — only the calls this bot actually makes."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import settings

log = logging.getLogger(__name__)

API_ROOT = "https://api.telegram.org"
# Telegram refuses anything larger, and a phone screenshot is far under it.
MAX_PHOTO_BYTES = 20 * 1024 * 1024


class TelegramError(RuntimeError):
    pass


@dataclass
class Button:
    text: str
    callback_data: str


def keyboard(*rows: list[Button]) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": b.text, "callback_data": b.callback_data} for b in row] for row in rows
        ]
    }


class TelegramClient:
    def __init__(self, token: str | None = None, *, timeout: float = 30.0) -> None:
        self.token = token or settings.telegram_bot_token
        if not self.token:
            raise TelegramError(
                "TELEGRAM_BOT_TOKEN is not set. Create a bot by messaging @BotFather on "
                "Telegram, then put the token it gives you in .env."
            )
        self.timeout = timeout

    def _call(self, method: str, **payload: Any) -> Any:
        url = f"{API_ROOT}/bot{self.token}/{method}"
        try:
            response = httpx.post(url, json=payload, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise TelegramError(f"{method} could not reach Telegram: {exc}") from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise TelegramError(f"{method} returned non-JSON ({response.status_code})") from exc

        if not data.get("ok"):
            raise TelegramError(f"{method} failed: {data.get('description', data)}")
        return data.get("result")

    # --- sending ------------------------------------------------------
    def send_message(
        self,
        chat_id: str | int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str | None = "HTML",
        disable_preview: bool = True,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "link_preview_options": {"is_disabled": disable_preview},
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self._call("sendMessage", **payload)

    def edit_message(
        self,
        chat_id: str | int,
        message_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str | None = "HTML",
    ) -> Any:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "link_preview_options": {"is_disabled": True},
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        # An empty markup clears the buttons, which is what we want after a decision.
        payload["reply_markup"] = reply_markup or {"inline_keyboard": []}
        return self._call("editMessageText", **payload)

    def answer_callback(self, callback_id: str, text: str = "", *, alert: bool = False) -> Any:
        return self._call(
            "answerCallbackQuery",
            callback_query_id=callback_id,
            text=text[:200],
            show_alert=alert,
        )

    def send_chat_action(self, chat_id: str | int, action: str = "typing") -> Any:
        return self._call("sendChatAction", chat_id=chat_id, action=action)

    # --- receiving ----------------------------------------------------
    def download_file(self, file_id: str) -> bytes:
        """Fetch a photo or document the user sent."""
        meta = self._call("getFile", file_id=file_id)
        path = meta.get("file_path")
        if not path:
            raise TelegramError("Telegram did not return a file path.")

        size = int(meta.get("file_size") or 0)
        if size > MAX_PHOTO_BYTES:
            raise TelegramError(f"That file is {size // 1024 // 1024} MB — too large.")

        url = f"{API_ROOT}/file/bot{self.token}/{path}"
        try:
            response = httpx.get(url, timeout=self.timeout)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise TelegramError(f"Could not download the file: {exc}") from exc
        return response.content

    # --- setup --------------------------------------------------------
    def set_webhook(self, url: str, *, secret_token: str | None = None) -> Any:
        payload: dict[str, Any] = {
            "url": url,
            "allowed_updates": ["message", "callback_query"],
            "drop_pending_updates": True,
        }
        if secret_token:
            payload["secret_token"] = secret_token
        return self._call("setWebhook", **payload)

    def delete_webhook(self) -> Any:
        return self._call("deleteWebhook", drop_pending_updates=True)

    def get_me(self) -> dict[str, Any]:
        return self._call("getMe")

    def webhook_info(self) -> dict[str, Any]:
        return self._call("getWebhookInfo")
