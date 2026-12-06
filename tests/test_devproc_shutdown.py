"""An owned dev server must not outlive the backend that was told to stop.

Kiro Crew stops an app's backend with SIGTERM (an app update, Disable,
Uninstall, or a gateway stop or restart). A dev server the backend started leads
its own session, so that signal never reaches it, and the only cleanup is the
backend's ``atexit`` hook. Python's default SIGTERM action ends the process
without running ``atexit``, so the dev server was left running with its port.
"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

APP_ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(
    os.name != "posix", reason="Kiro Crew stops a backend with SIGTERM on POSIX"
)

_DRIVER = textwrap.dedent("""
    import signal, subprocess, sys
    sys.path.insert(0, sys.argv[1])
    from backend import server

    # Python's own start-up handler, even when the test runner ignores SIGINT.
    signal.signal(signal.SIGINT, signal.default_int_handler)

    # Each stand-in dev server blocks reading the stdin it shares with this
    # driver, a pipe only the test writes to, so it also ends when the test
    # closes that pipe: the test never has to kill one by its pid. It holds no
    # end of the test's stdout pipe, so the driver's exit ends that stream.
    def _sleeper():
        return subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdin.buffer.read()"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    # Two owned dev servers, as _start_dev_proc records them: each leads its
    # own session.
    owned = [_sleeper(), _sleeper()]
    for index, child in enumerate(owned):
        server._DEV_PROCS[f"p{index}"] = {
            "proc": child,
            "pgid": child.pid,
            "url": f"http://127.0.0.1:{5173 + index}",
            "log": "",
            "proxy": None,
            "proxyUrl": "",
            "proxyFor": "",
        }
    # An adopted dev server (one the person started), recorded the way
    # front_with_proxy records one: no process, so it must be left running.
    # ``outside`` stands for it; nothing links the two, so this also catches a
    # stop that reaches processes the records do not name.
    outside = _sleeper()
    server._DEV_PROCS["adopted"] = {
        "proc": None,
        "pgid": None,
        "url": "http://127.0.0.1:5180",
        "proxy": None,
        "proxyUrl": "",
        "proxyFor": "",
        "adopted": True,
    }
    print(" ".join(str(child.pid) for child in owned), outside.pid, flush=True)
    raise SystemExit(server.main())
    """)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A reaped-by-nobody zombie still answers signal 0.
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            return handle.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


@pytest.mark.parametrize(
    "stop_signal",
    [
        pytest.param(signal.SIGTERM, id="sigterm-as-kiro-crew-stops-it"),
        pytest.param(signal.SIGINT, id="sigint-the-guarded-exit"),
    ],
)
def test_stopping_the_backend_stops_the_dev_servers_it_started(tmp_path, stop_signal):
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("KIROCREW_", "PYTHON"))
    }
    env.update(
        PORT=str(_free_port()),
        PYTHONUNBUFFERED="1",
        KIROCREW_APP_NAME="design-tweak",
        KIROCREW_APP_DATA_DIR=str(tmp_path / "data"),
        KIROCREW_HOME=str(tmp_path / "home"),
    )
    backend = subprocess.Popen(
        [sys.executable, "-c", _DRIVER, str(APP_ROOT)],
        cwd=str(APP_ROOT),
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    # Bounds the reads below: a backend that hangs is killed, its stdout ends.
    watchdog = threading.Timer(60, backend.kill)
    watchdog.start()
    try:
        assert backend.stdout is not None
        first = backend.stdout.readline().decode("utf-8", "replace")
        if not first.split() or not all(text.isdigit() for text in first.split()):
            backend.kill()
            rest = backend.stdout.read().decode("utf-8", "replace")
            pytest.fail(f"the driver did not start:\n{first}{rest}")
        *owned_text, outside_text = first.split()
        owned = [int(text) for text in owned_text]
        outside = int(outside_text)
        # main() prints this line once its listener is bound, after every
        # start-up step it runs; the stop is sent only then.
        for raw in backend.stdout:
            if "listening on" in raw.decode("utf-8", "replace"):
                break
        else:
            pytest.fail("the backend exited before it listened")
        backend.send_signal(stop_signal)
        backend.wait(timeout=60)
        # Each dev server is the backend's own child, stopped and reaped by its
        # exit pass, so once the backend has exited no clock wait is needed.
        assert [pid for pid in owned if _alive(pid)] == [], "a dev server outlived its backend"
        assert _alive(outside), "a dev server the backend did not start was stopped"
        assert backend.returncode == 0, f"the backend exited with {backend.returncode}"
    finally:
        watchdog.cancel()
        if backend.poll() is None:
            backend.kill()
            backend.wait()
        # Closing the shared stdin ends every stand-in still running.
        for stream in (backend.stdin, backend.stdout):
            if stream is not None:
                stream.close()
