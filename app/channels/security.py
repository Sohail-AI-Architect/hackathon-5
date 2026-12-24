"""Channel webhook signature helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
from collections.abc import Mapping


def compute_twilio_signature(auth_token: str, url: str, params: Mapping[str, str]) -> str:
    """
    Compute the X-Twilio-Signature value for a form-encoded webhook request.

    Twilio signs the exact URL followed by each POST parameter (sorted by key)
    as key + value, using HMAC-SHA1 with the account auth token.
    """
    payload = url + "".join(f"{key}{params[key]}" for key in sorted(params))
    digest = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_twilio_signature(
    auth_token: str,
    url: str,
    params: Mapping[str, str],
    signature: str | None,
) -> bool:
    """Validate X-Twilio-Signature using a constant-time comparison."""
    if not auth_token or not signature:
        return False
    expected = compute_twilio_signature(auth_token, url, params)
    return hmac.compare_digest(expected, signature)
