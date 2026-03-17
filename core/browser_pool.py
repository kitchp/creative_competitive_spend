#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Browser Pool — manages N persistent Chrome sessions for parallel processing.

Key design decisions
--------------------
* All slots are initialised (logged in) **concurrently** at startup and stay
  alive for the full duration of the pipeline run.  There is no per-row
  browser launch/teardown overhead.

* Slots are borrowed via ``pool.acquire()`` (a context manager) and returned
  automatically, so a thread holds a browser only while it needs one.

* Because the browser is released before downloads / OCR / LLM, those phases
  run fully in parallel across all threads without any browser contention.

* A health-check is run before each loan.  A dead session is re-initialised
  in-place (re-login) without interrupting other slots.

* Auth cookies are refreshed every COOKIE_REFRESH_INTERVAL uses so long-
  running pipelines keep working as Vivvix session tokens rotate.
"""

import logging
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from typing import Callable, Iterator, List, Optional, Tuple

from core.browser_worker import BrowserAuth, BrowserWorker

logger = logging.getLogger(__name__)

# Refresh auth cookies after this many uses to keep download auth valid
COOKIE_REFRESH_INTERVAL = 30


class PooledWorker:
    """One persistent Chrome session slot in the pool."""

    def __init__(self, slot_id: int, config_file: str) -> None:
        self.slot_id = slot_id
        self.config_file = config_file
        self.worker: Optional[BrowserWorker] = None
        self.auth: Optional[BrowserAuth] = None
        self._use_count: int = 0
        self._login_time: float = 0.0
        # Serialises re-initialisation of this individual slot
        self._reinit_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def initialize(self) -> bool:
        """Start Chrome, navigate to Vivvix, and log in. Idempotent."""
        with self._reinit_lock:
            # Clean up any existing session first
            if self.worker:
                try:
                    self.worker.close()
                except Exception:
                    pass
                self.worker = None
                self.auth = None

            try:
                self.worker = BrowserWorker(self.config_file)
                self.auth = self.worker.initialize_and_login()
                self._login_time = time.monotonic()
                self._use_count = 0
                logger.info("Pool slot %d: Chrome started and logged in", self.slot_id)
                return True
            except Exception as exc:
                logger.error("Pool slot %d: initialisation failed: %s", self.slot_id, exc)
                try:
                    if self.worker:
                        self.worker.close()
                except Exception:
                    pass
                self.worker = None
                self.auth = None
                return False

    def close(self) -> None:
        with self._reinit_lock:
            if self.worker:
                try:
                    self.worker.close()
                except Exception:
                    pass
                self.worker = None
                self.auth = None

    # ------------------------------------------------------------------
    # Health management (called while the slot is already "checked out")
    # ------------------------------------------------------------------

    def is_healthy(self) -> bool:
        """Quick liveness check — reads current_url from the live driver."""
        if not self.worker or not self.worker.driver:
            return False
        try:
            _ = self.worker.driver.current_url
            return True
        except Exception:
            return False

    def ensure_ready(self) -> bool:
        """
        Guarantee the slot is ready to use.

        * If the session has died → re-initialise (re-login).
        * Every COOKIE_REFRESH_INTERVAL uses → refresh auth cookies so that
          the ``BrowserAuth`` object passed to the downloader stays valid.

        Returns True if the slot is usable, False if recovery failed.
        """
        if not self.is_healthy():
            logger.warning(
                "Pool slot %d: session dead after %d uses — reinitialising",
                self.slot_id,
                self._use_count,
            )
            return self.initialize()

        # Periodic cookie refresh — keeps download auth valid over hours
        if self._use_count > 0 and self._use_count % COOKIE_REFRESH_INTERVAL == 0:
            try:
                refreshed = self.worker.refresh_auth()  # type: ignore[union-attr]
                if refreshed:
                    self.auth = refreshed
                    logger.debug(
                        "Pool slot %d: auth cookies refreshed at use #%d",
                        self.slot_id,
                        self._use_count,
                    )
            except Exception as exc:
                logger.warning(
                    "Pool slot %d: cookie refresh failed (slot still usable): %s",
                    self.slot_id,
                    exc,
                )

        return True


# ---------------------------------------------------------------------------


class BrowserPool:
    """
    Pool of *pool_size* persistent, logged-in Chrome sessions.

    Usage::

        pool = BrowserPool("permissions/config.json", pool_size=7)
        pool.initialize(progress_cb=lambda started, total: ...)

        with pool.acquire() as (worker, auth):
            data = worker.extract_media_urls(url)
            fresh_auth = worker.refresh_auth() or auth
        # browser slot is returned here — other threads can claim it

        pool.close_all()

    Thread safety
    -------------
    ``acquire()`` is safe to call from many threads simultaneously.
    Each slot is handed to at most one thread at a time (queue semantics).
    """

    def __init__(self, config_file: str, pool_size: int = 7) -> None:
        self.config_file = config_file
        self.pool_size = pool_size
        self._slots: List[PooledWorker] = []
        # Thread-safe FIFO of available slots
        self._available: queue.Queue = queue.Queue()

    # ------------------------------------------------------------------

    def initialize(
        self,
        progress_cb: Optional[Callable[[int, int], None]] = None,
    ) -> int:
        """
        Launch all Chrome sessions concurrently (parallel logins).

        *progress_cb(slots_ready, total_slots)* is called each time a slot
        becomes ready so the caller can update a progress bar.

        Returns the number of successfully started slots.
        Raises ``RuntimeError`` if zero slots start successfully.
        """
        slots = [PooledWorker(i, self.config_file) for i in range(self.pool_size)]
        ready_count = 0

        with ThreadPoolExecutor(
            max_workers=self.pool_size,
            thread_name_prefix="chrome-init",
        ) as executor:
            future_to_slot = {executor.submit(slot.initialize): slot for slot in slots}
            for future in as_completed(future_to_slot):
                slot = future_to_slot[future]
                ok: bool = future.result()
                if ok:
                    self._slots.append(slot)
                    self._available.put(slot)
                    ready_count += 1
                    logger.info(
                        "Browser pool: %d/%d slots ready", ready_count, self.pool_size
                    )
                else:
                    logger.error(
                        "Browser pool: slot %d failed to start", slot.slot_id
                    )
                if progress_cb:
                    progress_cb(ready_count, self.pool_size)

        if ready_count == 0:
            raise RuntimeError(
                "Browser pool: every Chrome slot failed to initialise. "
                "Check credentials in permissions/config.json and that "
                "Chrome / ChromeDriver are available."
            )

        logger.info(
            "Browser pool ready: %d/%d slots started", ready_count, self.pool_size
        )
        return ready_count

    # ------------------------------------------------------------------

    @contextmanager
    def acquire(
        self, timeout: float = 300.0
    ) -> Iterator[Tuple[BrowserWorker, BrowserAuth]]:
        """
        Borrow the next available slot (blocks up to *timeout* seconds).

        Yields ``(BrowserWorker, BrowserAuth)``.

        The slot is automatically returned to the pool when the ``with``
        block exits, even if an exception is raised.
        """
        try:
            slot: PooledWorker = self._available.get(timeout=timeout)
        except queue.Empty:
            raise RuntimeError(
                f"Browser pool: no slot became available within {timeout}s "
                f"(pool_size={self.pool_size}, all slots busy)"
            )

        try:
            if not slot.ensure_ready():
                raise RuntimeError(
                    f"Pool slot {slot.slot_id}: session could not be recovered"
                )
            # auth may have been refreshed by ensure_ready — always use slot.auth
            yield slot.worker, slot.auth  # type: ignore[misc]
        finally:
            slot._use_count += 1
            self._available.put(slot)

    # ------------------------------------------------------------------

    def active_count(self) -> int:
        """Number of successfully started slots."""
        return len(self._slots)

    def close_all(self) -> None:
        """Shut down all Chrome sessions and clean up resources."""
        for slot in self._slots:
            slot.close()
        self._slots.clear()
        logger.info("Browser pool closed")
