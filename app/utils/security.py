"""Security and authentication utilities."""

import hmac
import os
import sys
from typing import Optional

_DISALLOWED_PLACEHOLDER_SECRETS = {"test-secret-key-12345", "changeme", "default"}


def verify_webhook_secret(provided_secret: Optional[str], expected_secret: str) -> bool:
    """Safely verify incoming webhook secret against configured secret using constant-time comparison.

    Prevents timing attacks and rejects known placeholder secrets outside explicit test mode.
    """
    if not provided_secret or not expected_secret:
        return False
    expected_clean = expected_secret.strip()
    if not expected_clean:
        return False
    in_test = bool(os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules)
    if not in_test and expected_clean in _DISALLOWED_PLACEHOLDER_SECRETS:
        return False
    return hmac.compare_digest(provided_secret.strip(), expected_clean)
