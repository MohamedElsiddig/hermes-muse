"""Reentrant process/thread locks for the profile's shared mutation boundary."""

from contextlib import contextmanager
import os
import threading
import time

from .content_io import DomainError, check_cancelled
from .host import try_exclusive, unlock, unlocked

_guard = threading.Lock()
_locks = {}
_local = threading.local()
LOCK_WAIT_SECONDS = 2.0  # bounds each acquisition wait (RLock and OS lock, up to 2 s each); not the critical section
LOCK_POLL_SECONDS = 0.05


def lock_free(path):
    """Whether no process holds this lock. The OS releases a lock when its holder dies, however it died."""
    from .content_io import Files, open_at

    with Files(path.parent.parent).directory() as parent:
        fd = open_at(parent, path.name, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        return unlocked(fd)
    finally:
        os.close(fd)


@contextmanager
def file_lock(path):
    # One lock order for install/audit/content and record transactions.
    if path.name != "mutations.lock":
        with file_lock(path.parent / "mutations.lock"):
            with _file_lock(path):
                yield
    else:
        with _file_lock(path):
            yield


def _wait_expired():
    return DomainError("host_unavailable", "Muse lock wait expired; inspect the original request before retrying")


@contextmanager
def _file_lock(path):
    key = str(path.absolute())
    with _guard:
        lock = _locks.setdefault(key, threading.RLock())
    check_cancelled()
    if not lock.acquire(timeout=LOCK_WAIT_SECONDS):
        raise _wait_expired()
    try:
        held = getattr(_local, "held", {})
        _local.held = held
        if key in held:
            yield
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        from .content_io import Files, open_at

        if path.parent.name != "muse":
            raise ValueError("Lock must belong to the profile Muse root")
        with Files(path.parent.parent).directory() as parent:
            fd = open_at(parent, path.name, os.O_CREAT | os.O_RDWR, 0o600)
        acquired = False
        try:
            deadline = time.monotonic() + LOCK_WAIT_SECONDS
            while True:
                if time.monotonic() >= deadline:
                    raise _wait_expired()
                check_cancelled()
                if try_exclusive(fd):
                    acquired = True
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _wait_expired()
                time.sleep(min(LOCK_POLL_SECONDS, remaining))
            held[key] = fd
            try:
                yield
            finally:
                held.pop(key, None)
        finally:
            try:
                if acquired:
                    unlock(fd)
            finally:
                os.close(fd)
    finally:
        lock.release()
