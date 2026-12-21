"""Bounded lock waits (T21/K11): timeout, expired-wait guard, reentrancy, failure cleanup.

Stdlib only; temporary home only. Usage: python tests/locks_acceptance.py
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hermes_muse import host, locks
from hermes_muse.content_io import DomainError

FAILED = []
_MONOTONIC = time.monotonic

CHILD_LOCK = """
import json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from hermes_muse.content_io import DomainError
from hermes_muse.locks import file_lock
path, sentinel = Path(sys.argv[2]), Path(sys.argv[3])
started = time.monotonic()
try:
    with file_lock(path):
        sentinel.write_text("wrote", encoding="utf-8")
    print(json.dumps({"outcome": "acquired", "elapsed": time.monotonic() - started}), flush=True)
except DomainError as exc:
    print(json.dumps({"outcome": "error", "code": exc.code, "message": str(exc),
                      "elapsed": time.monotonic() - started}), flush=True)
"""

CHILD_PROBE = """
import os, sys
sys.path.insert(0, sys.argv[1])
from hermes_muse.host import try_exclusive, unlock
fd = os.open(sys.argv[2], os.O_RDWR)
try:
    ok = try_exclusive(fd)
    if ok:
        unlock(fd)
    print("acquired" if ok else "blocked", flush=True)
finally:
    os.close(fd)
"""


def check(name, ok, detail=""):
    print(
        f"{name} {'PASS' if ok else 'FAIL'} {json.dumps(detail, ensure_ascii=False, sort_keys=True, default=str)[:600]}"
    )
    if not ok:
        FAILED.append(name)


def child(code, *args):
    proc = subprocess.run(
        [sys.executable, "-c", code, str(ROOT), *[str(a) for a in args]],
        capture_output=True,
        text=True,
        timeout=20,
    )
    lines = proc.stdout.strip().splitlines()
    return proc.returncode, lines[-1] if lines else proc.stderr[-300:]


def child_probe(path):
    code, out = child(CHILD_PROBE, path)
    return code, out


def probe_lock(path):
    fd = os.open(path, os.O_RDWR)
    try:
        ok = host.try_exclusive(fd)
        if ok:
            host.unlock(fd)
        return ok
    finally:
        os.close(fd)


def thread_acquire(path, result):
    def run():
        try:
            with locks.file_lock(path):
                result.append("ok")
        except Exception as exc:
            result.append(f"error:{type(exc).__name__}:{exc}")

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(3.0)
    return not thread.is_alive() and result == ["ok"], result


def main():
    saved_env = dict(os.environ)
    for key in list(os.environ):
        if key.startswith("HERMES_SESSION_") or key in (
            "HERMES_CRON_SESSION",
            "HERMES_AGENT",
            "HERMES_PLATFORM",
            "HERMES_DELEGATED_CHILD_CONTEXT",
        ):
            os.environ.pop(key)
    failed_before = len(FAILED)
    try:
        with tempfile.TemporaryDirectory(prefix="muse-locks-") as tmp:
            home = Path(tmp).resolve()
            (home / "muse").mkdir(parents=True)
            path = home / "muse" / "mutations.lock"

            # Uncontended baseline and lock_free.
            with locks.file_lock(path):
                held_ok = True
            check(
                "uncontended file_lock acquire/release and lock_free",
                held_ok and locks.lock_free(path) and probe_lock(path),
                {"free": locks.lock_free(path)},
            )

            # (a) contended acquisition times out from a thread and a subprocess.
            thread_result, thread_elapsed = [], {}
            sentinel_thread = home / "thread-sentinel"
            sentinel_child = home / "child-sentinel"
            started = _MONOTONIC()
            with locks.file_lock(path):

                def contend_thread():
                    t0 = _MONOTONIC()
                    try:
                        with locks.file_lock(path):
                            sentinel_thread.write_text("wrote", encoding="utf-8")
                        thread_result.append("acquired")
                    except DomainError as exc:
                        thread_result.append(exc.code)
                        thread_elapsed["elapsed"] = _MONOTONIC() - t0

                thread = threading.Thread(target=contend_thread)
                thread.start()
                proc = subprocess.Popen(
                    [
                        sys.executable,
                        "-c",
                        CHILD_LOCK,
                        str(ROOT),
                        str(path),
                        str(sentinel_child),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                out, err = proc.communicate(timeout=20)
                thread.join(10.0)
            total_elapsed = _MONOTONIC() - started
            try:
                child_data = json.loads(out.strip().splitlines()[-1])
            except (ValueError, IndexError):
                child_data = {"raw": out, "err": err[-300:]}
            check(
                "contended thread wait expires with host_unavailable, no deferred write",
                thread_result == ["host_unavailable"]
                and not sentinel_thread.exists()
                and 1.0 <= thread_elapsed.get("elapsed", 0) < 4.0,
                {"result": thread_result, "elapsed": thread_elapsed.get("elapsed")},
            )
            check(
                "contended subprocess wait expires with host_unavailable, no deferred write",
                child_data.get("outcome") == "error"
                and child_data.get("code") == "host_unavailable"
                and not sentinel_child.exists()
                and 1.0 <= child_data.get("elapsed", 0) < 4.0
                and total_elapsed < 6.0,
                {"child": child_data, "total": total_elapsed},
            )

            # (b) expired-wait guard: after deadline passes, reject before another OS attempt.
            holder_fd = os.open(path, os.O_RDWR)
            assert host.try_exclusive(holder_fd)
            clock = {"now": 0.0}
            released = {"holder": False}

            def fake_monotonic():
                return clock["now"]

            def fake_sleep(seconds):
                assert seconds > 0, seconds
                clock["now"] += 3.0
                if not released["holder"]:
                    host.unlock(holder_fd)
                    released["holder"] = True

            real_try = host.try_exclusive
            calls = []

            def counting_try(fd):
                calls.append(1)
                return real_try(fd)

            sentinel_guard = home / "guard-sentinel"
            reached = []
            error = None
            try:
                with (
                    mock.patch.object(locks, "time", SimpleNamespace(monotonic=fake_monotonic, sleep=fake_sleep)),
                    mock.patch.object(locks, "try_exclusive", counting_try),
                ):
                    try:
                        with locks.file_lock(path):
                            reached.append(True)
                            sentinel_guard.write_text("wrote", encoding="utf-8")
                    except DomainError as exc:
                        error = exc
            finally:
                if not released["holder"]:
                    host.unlock(holder_fd)
                os.close(holder_fd)
            check(
                "expired wait raises host_unavailable before retrying the OS lock",
                isinstance(error, DomainError)
                and error.code == "host_unavailable"
                and len(calls) == 1
                and clock["now"] >= 2.0
                and not reached
                and not sentinel_guard.exists(),
                {
                    "code": getattr(error, "code", None),
                    "calls": len(calls),
                    "clock": clock["now"],
                },
            )

            # No held entry and no stuck thread lock after the timeout.
            fresh = []
            thread_ok, fresh = thread_acquire(path, [])
            check(
                "after expired wait: RLock released and fresh thread acquisition succeeds",
                thread_ok
                and probe_lock(path)
                and str(path.absolute()) not in getattr(locks._local, "held", {}),
                {"thread": fresh, "free": probe_lock(path)},
            )

            # (c) reentrant nested acquisition does not wait; outer exclusion still blocks others.
            nested_ok = False
            outer_before = inner_probe = after_release = None
            started_nested = _MONOTONIC()
            with locks.file_lock(path):
                outer_before = child_probe(path)
                with locks.file_lock(path):
                    inner_probe = child_probe(path)
                nested_ok = True
            nested_elapsed = _MONOTONIC() - started_nested
            after_release = child_probe(path)
            check(
                "reentrant nested file_lock keeps outer exclusion; released after outer exit",
                nested_ok
                and nested_elapsed < 2.5
                and outer_before == (0, "blocked")
                and inner_probe == (0, "blocked")
                and after_release == (0, "acquired"),
                {
                    "outer": outer_before,
                    "inner": inner_probe,
                    "after": after_release,
                    "elapsed": nested_elapsed,
                },
            )

            # (c2) cancellation is checked before acquiring; no lock or fd left behind.
            cancel_error = None
            with mock.patch.object(host, "interrupted", lambda: True):
                try:
                    with locks.file_lock(path):
                        raise AssertionError("body must not run when interrupted")
                except DomainError as exc:
                    cancel_error = exc
            check(
                "interrupted host rejects before acquiring with outcome_unknown",
                isinstance(cancel_error, DomainError)
                and cancel_error.code == "outcome_unknown"
                and locks.lock_free(path)
                and str(path.absolute()) not in getattr(locks._local, "held", {}),
                {
                    "code": getattr(cancel_error, "code", None),
                    "free": locks.lock_free(path),
                },
            )

            # (c3) non-mutations.lock path takes mutations.lock first, is reentrant, releases both.
            install_path = home / "muse" / "install.lock"
            order = []
            with locks.file_lock(install_path):
                order.append(probe_lock(path))
                order.append(child_probe(install_path))
                with locks.file_lock(install_path):
                    order.append(child_probe(install_path))
            order.append(child_probe(path))
            order.append(child_probe(install_path))
            check(
                "install.lock path holds mutations.lock first, reentrant, releases both",
                order
                == [
                    False,
                    (0, "blocked"),
                    (0, "blocked"),
                    (0, "acquired"),
                    (0, "acquired"),
                ]
                and locks.lock_free(path)
                and locks.lock_free(install_path),
                {"order": order},
            )

            # (d) a failure inside the critical section releases fd lock and thread lock.
            boom = False
            try:
                with locks.file_lock(path):
                    raise RuntimeError("synthetic failure")
            except RuntimeError:
                boom = True
            result_d = []
            d_ok, result_d = thread_acquire(path, result_d)
            check(
                "exception in critical section releases fd lock and RLock",
                boom
                and d_ok
                and probe_lock(path)
                and str(path.absolute()) not in getattr(locks._local, "held", {}),
                {"thread": result_d, "free": probe_lock(path)},
            )

            # Uncontended acquire/release still works after all failures.
            after_ok = False
            with locks.file_lock(path):
                after_ok = locks.lock_free(path) is False
            check(
                "uncontended file_lock works after failure paths",
                after_ok and locks.lock_free(path) and probe_lock(path),
                {"after": after_ok},
            )
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
    if FAILED:
        return 1
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception as exc:
        print(f"locks_acceptance crashed: {exc!r}")
        print("RESULT FAIL locks_acceptance")
        sys.exit(1)
    print(f"RESULT {'FAIL' if code else 'PASS'} locks_acceptance")
    sys.exit(1 if code else 0)
