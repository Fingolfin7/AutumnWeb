"""Small cache-backed rate limits for the public account forms."""

import hashlib

from django.core.cache import cache


def client_ip(request):
    # Render's proxy puts the client first in X-Forwarded-For. A client can forge
    # that header, so every caller pairs this with a limit it can't dodge.
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return forwarded.split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")


def over_limit(purpose, identity, limit, window=3600):
    """Count one attempt; True once more than `limit` happened within `window` seconds."""
    key = "throttle:" + purpose + ":" + hashlib.sha256(str(identity).lower().encode()).hexdigest()
    if cache.add(key, 1, timeout=window):
        return False
    try:
        return cache.incr(key) > limit
    except ValueError:  # Expired between add and incr.
        cache.set(key, 1, timeout=window)
        return False
