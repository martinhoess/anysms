"""Minimal client for the AnySMS HTTP gateway."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlencode

import aiohttp
from yarl import URL

DOMAIN = "anysms"
CONF_GATEWAY = "gateway"
CONF_SENDER = "sender"
CONF_RECIPIENT = "recipient"
CONF_STATUS_REPORT = "status_report"
CONF_WEBHOOK_ID = "webhook_id"
SUBENTRY_RECIPIENT = "recipient"
EVENT_STATUS = "anysms_status"
EVENT_SENT = "anysms_sent"
# status report: 0 delivered, 1 buffered, 2 not deliverable (AnySMS customer area)
STATUS = {"0": "delivered", "1": "buffered", "2": "failed"}
GATEWAYS = [20, 28, 29]
# GSM 03.38 alphabet: the gateway drops other characters from plain text (° in the real test 15.12.2026);
# 0x09 left out, it is Ç or ç depending on the table
GSM7 = set(
    "@£$¥èéùìò\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
GSM7_EXT = set("^{}\\[~]|€\f")  # two septets each

SEND_URL = "https://www.any-sms.biz/gateway/send_sms.php"
BALANCE_URL = "https://www.any-sms.biz/gateway/balance.php"
TIMEOUT = aiohttp.ClientTimeout(total=10)

ERRORS = {
    -1: "Wrong customer id or API key",
    -2: "Wrong IP",
    -3: "No sufficient credit (main account)",
    -4: "No sufficient credit (sub account)",
    -5: "SMS could not be accepted / sent",
    -6: "Gateway to this network not available",
    -9: "Spam block (same text to the same number within 3 minutes)",
    -18: "Missing price information (premium numbers)",
}


class AnySmsError(Exception):
    """Gateway refused the request; code is None if it was not reachable or answered oddly."""

    def __init__(self, code: int | None, text: str | None = None, *, unreachable: bool = False) -> None:
        """Store the gateway error code; unreachable only for network errors."""
        self.code = code
        self.unreachable = unreachable
        text = text or (
            "Gateway not reachable" if code is None else ERRORS.get(code, "Unknown error")
        )
        super().__init__(text if code is None else f"{text} (err:{code})")


def valid_sender(sender: str) -> bool:
    """API: at most 16 digits or 11 characters."""
    return re.fullmatch(r"\d{1,16}|.{1,11}", sender) is not None


def normalize_recipient(number: str) -> str | None:
    """Return 00… without separators, None if it is no international number."""
    number = re.sub(r"^\+", "00", re.sub(r"[\s/-]", "", number))
    return number if re.fullmatch(r"00\d{4,15}", number) else None


async def _async_get(session: aiohttp.ClientSession, url: str, params: dict[str, Any]) -> str:
    try:
        # the gateway reads ISO-8859-15 (API doc); aiohttp would encode params as UTF-8
        query = urlencode(params, encoding="iso-8859-15", errors="replace")
        async with session.get(URL(f"{url}?{query}", encoded=True), timeout=TIMEOUT) as resp:
            resp.raise_for_status()
            return await resp.text(encoding="iso-8859-1")
    except (aiohttp.ClientError, TimeoutError):
        # from None: aiohttp errors carry the URL, and the URL carries the API key
        raise AnySmsError(None, unreachable=True) from None


async def async_send(session: aiohttp.ClientSession, params: dict[str, Any]) -> dict[str, str]:
    """Call send_sms.php and return the response lines (err, Nummer, Restguthaben, ...)."""
    text = await _async_get(session, SEND_URL, params)
    result = dict(line.split(":", 1) for line in text.splitlines() if ":" in line)
    try:
        code = int(result["err"])
    except (KeyError, ValueError):
        raise AnySmsError(None) from None
    if code:
        raise AnySmsError(code)
    return result


async def async_balance(session: aiohttp.ClientSession, client_id: int, api_key: str) -> float:
    """Credit of the main account in EUR (balance.php answers XML in cent)."""
    text = await _async_get(
        session, BALANCE_URL, {"id": client_id, "pass": api_key, "mode": "get-balance"}
    )
    error = re.search(r"<error>(\d+)</error>", text)
    balance = re.search(r"<balance>(-?[\d.]+)</balance>", text)
    if error is None:
        raise AnySmsError(None)
    if error[1] != "0" or balance is None:
        # balance.php has its own positive codes; 1 and 2 mean the same as -1 and -2 of send
        code = {"1": -1, "2": -2}.get(error[1])
        raise AnySmsError(code, None if code else f"balance.php error {error[1]}")
    return round(float(balance[1]) / 100, 2)


def balance_from_send(result: dict[str, str]) -> float | None:
    """Restguthaben:18.22 EUR -> 18.22."""
    match = re.match(r"\s*(-?[\d.]+)", result.get("Restguthaben", ""))
    return float(match[1]) if match else None
