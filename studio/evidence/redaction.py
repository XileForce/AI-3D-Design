"""Sanitize execution receipts so secrets, serials, and private URLs never leak."""

from __future__ import annotations

import re
from typing import Any

_SECRET_KEYS = frozenset({"token", "access_token", "authorization", "password", "secret", "serial", "serial_number", "ip", "ip_address"})
_URL_TOKEN_RE = re.compile(r"(token|access_token|auth)=[^&\s]+", re.I)
_BEARER_RE = re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.I)
_SERIAL_RE = re.compile(r"0948[a-zA-Z0-9]{8,}", re.I)
_IPV4_RE = re.compile(r"\b(?:192\.168|10\.\d+|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+\b")


def redact_string(value: str) -> str:
    s = _BEARER_RE.sub("Bearer [REDACTED]", value)
    s = _URL_TOKEN_RE.sub(r"\1=[REDACTED]", s)
    s = _SERIAL_RE.sub("[REDACTED_SERIAL]", s)
    s = _IPV4_RE.sub("[REDACTED_LAN_IP]", s)
    return s


def redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if str(k).lower() in _SECRET_KEYS:
                out[k] = "[REDACTED]"
            else:
                out[k] = redact(v)
        return out
    if isinstance(obj, list):
        return [redact(item) for item in obj]
    if isinstance(obj, str):
        return redact_string(obj)
    return obj
