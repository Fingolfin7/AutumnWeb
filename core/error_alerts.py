"""Email the owner when Autumn breaks: once per kind of error a day, not once per failure.

Attached to every logger by settings when ERROR_ALERTS is on, so anything logged
at ERROR (all unhandled 500s included) can send one. State is per process: a
deploy starts it afresh, so an error that survives a deploy is reported again.
"""

import logging
import os
import threading
import time
import traceback
from pathlib import Path

REPEAT_AFTER = 24 * 60 * 60
# Browser reports come from any signed-in user, so they get a smaller budget
# that can't use up the server's.
DAILY_LIMIT = {"server": 10, "browser": 3}
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)


def _own_frame(tb):
    """The deepest frame in Autumn's own code, else the deepest one."""
    frames = traceback.extract_tb(tb)
    own = [f for f in frames if f.filename.startswith(PROJECT_ROOT) and "site-packages" not in f.filename]
    return (own or frames or [None])[-1]


def _identify(record):
    """(what makes this error the same as another, its one-line title)."""
    if record.exc_info and record.exc_info[0]:
        kind, _, tb = record.exc_info
        frame = _own_frame(tb)
        where = f"{Path(frame.filename).name}:{frame.name}" if frame else record.name
        return (kind.__name__, where), f"{kind.__name__} in {where}"
    key = getattr(record, "alert_key", None)
    if key is None:
        # django.request logs a 5xx response as ("%s: %s", reason, path).
        key = record.getMessage() if record.name == "django.request" else record.msg
    return (record.name, str(key)), record.getMessage()


class ErrorAlertHandler(logging.Handler):
    def __init__(self, level=logging.ERROR):
        super().__init__(level)
        self._seen = {}  # identity -> [when it was emailed, times since]
        self._sent = {source: [] for source in DAILY_LIMIT}

    def emit(self, record):  # Runs under the handler's lock.
        # Bad Host headers and the like are someone probing, not Autumn failing.
        if record.name.startswith("django.security"):
            return
        try:
            message = self._message(record, time.time())
            if message:
                threading.Thread(target=send_alert, args=message, daemon=True).start()
        except Exception:
            self.handleError(record)

    def _message(self, record, now):
        """(subject, body) for an error worth an email now, else None."""
        identity, title = _identify(record)
        since = now - REPEAT_AFTER
        seen = self._seen.get(identity)
        if seen and seen[0] > since:
            seen[1] += 1
            return None
        source = getattr(record, "alert_source", "server")
        sent = self._sent[source] = [when for when in self._sent[source] if when > since]
        if len(sent) >= DAILY_LIMIT[source]:
            return None
        sent.append(now)
        self._seen = {key: value for key, value in self._seen.items() if value[0] > since}
        self._seen[identity] = [now, 0]

        title = " ".join(title.split())[:150]
        lines = [title, "", f"Logger: {record.name}"]
        request = getattr(record, "request", None)
        if request is not None:
            # The path only: a query string can hold search words.
            lines.append(f"Request: {request.method} {request.path}")
            user = getattr(request, "_cached_user", None)
            if user is not None:
                lines.append(f"User id: {user.pk}")
        if commit := os.environ.get("RENDER_GIT_COMMIT"):
            lines.append(f"Version: {commit[:7]}")
        if seen:
            lines.append(f"Also happened {seen[1]} more time(s) after the last email about it.")
        detail = getattr(record, "alert_detail", "")
        if record.exc_info and record.exc_info[0]:
            detail = "".join(traceback.format_exception(*record.exc_info))
        if detail:
            lines += ["", detail[-6000:]]
        lines += ["", "You won't get another email about this error for 24 hours. The logs have every occurrence."]
        if len(sent) == DAILY_LIMIT[source]:
            lines.append(f"This is today's last {source} alert; anything else new is only in the logs.")
        return f"Autumn error: {title}", "\n".join(lines)


def send_alert(subject, body):
    from django.conf import settings
    from django.contrib.auth.models import User
    from django.core.mail import send_mail
    from django.db import connection

    try:
        # ERROR_ALERT_EMAILS needs no database, so it still works when that is what broke.
        to = settings.ERROR_ALERT_EMAILS or list(
            User.objects.filter(is_superuser=True, is_active=True).exclude(email="").values_list("email", flat=True)
        )
        if to:
            send_mail(subject, body, None, to)
    except Exception:
        # A warning, so a failed alert can't raise another alert.
        logging.getLogger("main").warning("Could not send an error alert", exc_info=True)
    finally:
        if threading.current_thread() is not threading.main_thread():
            connection.close()
