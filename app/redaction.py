from __future__ import annotations

import re
from collections.abc import Iterable


_URL_CREDENTIALS_RE = re.compile(r"\b(https?://)[^\s/@]+@", re.IGNORECASE)
_HIDDEN = "[скрыто]"


def redact_sensitive(text: str, secrets: Iterable[str | None] = ()) -> str:
    result = text
    for secret in secrets:
        if secret:
            result = result.replace(secret, _HIDDEN)
    return _URL_CREDENTIALS_RE.sub(rf"\g<1>{_HIDDEN}@", result)


def safe_error(exc: Exception, secrets: Iterable[str | None] = (), limit: int = 1000) -> str:
    message = redact_sensitive(str(exc), secrets)
    return message.replace("\r", " ").replace("\n", " ")[:limit]
