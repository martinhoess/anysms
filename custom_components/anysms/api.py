"""Minimal client for the AnySMS HTTP gateway (send_sms.php)."""

from __future__ import annotations

from typing import Any

import aiohttp

DOMAIN = "anysms"
CONF_GATEWAY = "gateway"
CONF_SENDER = "sender"
CONF_RECIPIENT = "recipient"
GATEWAYS = [20, 28, 29]

SEND_URL = "https://www.any-sms.biz/gateway/send_sms.php"
TIMEOUT = aiohttp.ClientTimeout(total=10)

ERRORS = {
    -1: "Wrong customer id or gateway password",
    -2: "Wrong IP",
    -3: "No sufficient credit (main account)",
    -4: "No sufficient credit (sub account)",
    -5: "SMS could not be accepted / sent",
    -6: "Gateway to this network not available",
    -9: "Spam block (same text to the same number within 3 minutes)",
    -18: "Missing price information (premium numbers)",
}


class AnySmsError(Exception):
    """Gateway refused the request; code is None if it was not reachable."""

    def __init__(self, code: int | None) -> None:
        """Store the gateway error code."""
        self.code = code
        text = "Gateway not reachable" if code is None else ERRORS.get(code, "Unknown error")
        super().__init__(f"{text} (err:{code})" if code is not None else text)


async def async_send(session: aiohttp.ClientSession, params: dict[str, Any]) -> dict[str, str]:
    """Call send_sms.php and return the response lines (err, Nummer, Preis, ...)."""
    try:
        async with session.get(SEND_URL, params=params, timeout=TIMEOUT) as resp:
            resp.raise_for_status()
            text = await resp.text(encoding="iso-8859-1")
    except (aiohttp.ClientError, TimeoutError):
        # from None: aiohttp errors carry the URL, and the URL carries the password
        raise AnySmsError(None) from None
    result = dict(line.split(":", 1) for line in text.splitlines() if ":" in line)
    try:
        code = int(result["err"])
    except (KeyError, ValueError):
        raise AnySmsError(None) from None
    if code:
        raise AnySmsError(code)
    return result
