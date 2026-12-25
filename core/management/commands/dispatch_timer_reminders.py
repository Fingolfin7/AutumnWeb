"""Claim timer reminders and deliver their durable push outbox events."""

import time
from uuid import uuid4

from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from core.services.reminder_dispatcher import LOCK_KEY, run_dispatch_pass


class Command(BaseCommand):
    help = "Dispatch due timer and proactive Web Push notifications."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group()
        group.add_argument(
            "--once",
            action="store_true",
            help="Run one bounded pass (the default, suitable for cron).",
        )
        group.add_argument(
            "--loop",
            action="store_true",
            help="Poll until --max-seconds is reached.",
        )
        parser.add_argument("--max-seconds", type=float, default=30.0)
        parser.add_argument("--interval-seconds", type=float, default=1.0)
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        if options["max_seconds"] <= 0:
            raise CommandError("--max-seconds must be positive.")
        if options["interval_seconds"] < 0:
            raise CommandError("--interval-seconds cannot be negative.")
        if options["limit"] < 1:
            raise CommandError("--limit must be positive.")

        lock_token = uuid4().hex
        try:
            # The lock must outlast the whole bounded loop.
            timeout = max(60, int(options["max_seconds"] + options["interval_seconds"] + 30))
            acquired = cache.add(LOCK_KEY, lock_token, timeout=timeout)
        except Exception as exc:  # A broken cache must not run two dispatchers.
            raise CommandError("Unable to acquire the timer dispatcher lock.") from exc
        if not acquired:
            self.stdout.write("Timer reminder dispatcher is already running.")
            return

        deadline = time.monotonic() + options["max_seconds"]
        total_stopped = total_claimed = total_flushed = 0
        try:
            while True:
                close_old_connections()
                stopped, claimed, flushed = run_dispatch_pass(limit=options["limit"])
                total_stopped += stopped
                total_claimed += len(claimed)
                total_flushed += flushed
                remaining = deadline - time.monotonic()
                if not options["loop"] or remaining <= 0:
                    break
                time.sleep(min(options["interval_seconds"], remaining))
            self.stdout.write(
                self.style.SUCCESS(
                    "Processed timers: stopped=%d claimed=%d flushed=%d"
                    % (total_stopped, total_claimed, total_flushed)
                )
            )
        finally:
            # Avoid deleting a lock that may have expired and been acquired by
            # a later process.  The get/delete pair is best effort; the TTL is
            # the hard safety boundary.
            try:
                if cache.get(LOCK_KEY) == lock_token:
                    cache.delete(LOCK_KEY)
            except Exception:
                pass
