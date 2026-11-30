"""The helpers this app keeps for itself instead of reaching the host's private names.

Each one carries no security decision of the host's: the extended-length prefix
fold, the retried rename that publishes a state file, the parent pid read for the
Windows ownership walk, the listener tables parsed from the trusted ``lsof`` and
``netstat``, and the stop of the dev server this backend spawned. The stop is the
one with a boundary of its own, so most of these tests pin what it refuses to
signal: anything but the ``Popen`` this process started.
"""

from __future__ import annotations

import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from backend import _host, dev_preview, server

posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")


class _ModuleWith:
    """A module as ``_host`` sees it, with only the named attributes replaced.

    The global ``os``, ``time`` and ``subprocess`` modules are shared by every
    thread in the process, the real host's own helpers included, so a fake is
    handed to ``_host`` alone.
    """

    def __init__(self, module, **overrides) -> None:
        self._module = module
        self.__dict__.update(overrides)

    def __getattr__(self, name: str):
        return getattr(self._module, name)


def _patch_host(monkeypatch, name: str, **overrides) -> None:
    monkeypatch.setattr(_host, name, _ModuleWith(getattr(_host, name), **overrides))


# --- paths and the state-file rename ---------------------------------------------------


def test_the_strip_of_the_extended_length_prefix():
    strip = _host.strip_extended_length_prefix
    assert strip("\\\\?\\C:\\proj") == "C:\\proj"
    assert strip("\\\\?\\UNC\\host\\share") == "\\\\host\\share"
    assert strip("/home/u/proj") == "/home/u/proj"


def test_the_state_file_rename_replaces_the_destination(tmp_path):
    src, dst = tmp_path / "config.json.tmp", tmp_path / "config.json"
    src.write_text("new", encoding="utf-8")
    dst.write_text("old", encoding="utf-8")
    _host.replace_file(src, dst)
    assert dst.read_text(encoding="utf-8") == "new" and not src.exists()


def test_a_held_destination_is_retried_on_windows(monkeypatch):
    calls: list[tuple[str, str]] = []

    def replace(src, dst):
        calls.append((src, dst))
        if len(calls) < 3:
            raise PermissionError("held by a reader")

    monkeypatch.setattr(_host, "IS_POSIX", False)
    _patch_host(monkeypatch, "os", replace=replace)
    _patch_host(monkeypatch, "time", sleep=lambda _s: None)
    _host.replace_file("a", "b")
    assert calls == [("a", "b")] * 3


def test_the_retry_is_bounded_and_the_last_failure_propagates(monkeypatch):
    calls: list[int] = []

    def replace(_src, _dst):
        calls.append(1)
        raise PermissionError("held for good")

    monkeypatch.setattr(_host, "IS_POSIX", False)
    _patch_host(monkeypatch, "os", replace=replace)
    _patch_host(monkeypatch, "time", sleep=lambda _s: None)
    with pytest.raises(PermissionError):
        _host.replace_file("a", "b")
    assert len(calls) == _host._REPLACE_ATTEMPTS


def test_posix_never_retries_a_refused_rename(monkeypatch):
    calls: list[int] = []

    def replace(_src, _dst):
        calls.append(1)
        raise PermissionError("not yours")

    monkeypatch.setattr(_host, "IS_POSIX", True)
    _patch_host(monkeypatch, "os", replace=replace)
    with pytest.raises(PermissionError):
        _host.replace_file("a", "b")
    assert calls == [1]


# --- the parent pid read --------------------------------------------------------------


@pytest.mark.usefixtures("bare_host")
def test_get_ppid_reads_this_processs_own_parent():
    if sys.platform == "darwin":
        # No /proc and no Toolhelp: the walk is never asked there (POSIX proves
        # ownership through the process group), and "no parent known" claims nothing.
        assert _host.get_ppid(os.getpid()) == 0
    else:
        assert _host.get_ppid(os.getpid()) == os.getppid()


@pytest.mark.usefixtures("bare_host")
@pytest.mark.parametrize("pid", [0, -1, True, "12"])
def test_get_ppid_claims_no_parent_for_a_bad_pid(pid):
    assert _host.get_ppid(pid) == 0


# --- the listener tables ----------------------------------------------------------------


class _SubprocessWithRun:
    """The ``subprocess`` module as ``server`` sees it, with only ``run`` replaced.

    The global ``subprocess`` is shared by every thread in the process, the real
    host's own helpers included, so a fake reaches ``server`` alone.
    """

    def __init__(self, run) -> None:
        self.run = run

    def __getattr__(self, name: str):
        return getattr(subprocess, name)


def test_lsof_listeners_on_one_port():
    asked: list[list[str]] = []
    records = [
        {"pid": "42", "name": "127.0.0.1:5173"},
        {"pid": "43", "name": "*:5173"},
        {"pid": "44", "name": "[::1]:5173"},
        {"pid": "45", "name": "127.0.0.1:51730"},
        {"pid": "x", "name": "127.0.0.1:5173"},
        {"pid": "42", "name": "127.0.0.1:5173"},
    ]
    runtime = SimpleNamespace(_lsof_fields=lambda args: (asked.append(args), records)[1])
    found = dev_preview.lsof_port_listeners(runtime, 5173)
    assert found == [
        dev_preview.PortListener(42, "127.0.0.1"),
        dev_preview.PortListener(43, "*"),
        dev_preview.PortListener(44, "::1"),
    ]
    assert asked == [["-nP", "-iTCP:5173", "-sTCP:LISTEN", "-Fpn"]]


_NETSTAT = [
    "",
    "Active Connections",
    "",
    "  Proto  Local Address          Foreign Address        State           PID",
    "  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1012",
    "  TCP    127.0.0.1:5173         0.0.0.0:0              LISTENING       4242",
    "  TCP    127.0.0.1:51730        0.0.0.0:0              LISTENING       4243",
    "  TCP    127.0.0.1:5173         127.0.0.1:60001        ESTABLISHED     4242",
    "  TCP    [::]:5173              [::]:0                 ABHÖREN         4244",
    "  UDP    0.0.0.0:5173           *:*                                    4245",
    "  TCP    10.0.0.5:5173          0.0.0.0:0              LISTENING       notapid",
]


def test_netstat_listeners_on_one_port_in_any_locale():
    runtime = SimpleNamespace(_netstat_lines=lambda: _NETSTAT)
    assert dev_preview.netstat_port_listeners(runtime, 5173) == [
        dev_preview.PortListener(4242, "127.0.0.1", "4"),
        dev_preview.PortListener(4244, "::", "6"),
    ]


@pytest.mark.parametrize("port", [0, 65536, True, "5173"])
def test_no_table_is_read_for_an_impossible_port(port):
    def refuse(*_args):
        raise AssertionError("no table may be read")

    runtime = SimpleNamespace(_netstat_lines=refuse, _lsof_fields=refuse)
    assert dev_preview.netstat_port_listeners(runtime, port) == []
    assert dev_preview.lsof_port_listeners(runtime, port) == []


def test_the_listener_table_is_the_platforms_own(monkeypatch):
    monkeypatch.setattr(server, "_netstat_lines", lambda: _NETSTAT)
    monkeypatch.setattr(server, "_lsof_fields", lambda _args: [{"pid": "7", "name": "*:5173"}])
    monkeypatch.setattr(server, "IS_POSIX", False)
    assert [entry.pid for entry in server._tcp_listeners(5173)] == [4242, 4244]
    monkeypatch.setattr(server, "IS_POSIX", True)
    assert [entry.pid for entry in server._tcp_listeners(5173)] == [7]


def test_netstat_runs_only_from_the_trusted_directories(monkeypatch):
    ran: list[tuple[list[str], dict]] = []

    def run(argv, **kwargs):
        ran.append((argv, kwargs))
        return SimpleNamespace(returncode=0, stdout="\n".join(_NETSTAT))

    monkeypatch.setattr(server, "subprocess", _SubprocessWithRun(run))
    monkeypatch.setattr(server, "trusted_system_bin", lambda _name: None)
    assert server._netstat_lines() == []
    assert ran == []

    monkeypatch.setattr(server, "trusted_system_bin", lambda name: f"C:\\Windows\\System32\\{name}.exe")
    assert server._netstat_lines() == _NETSTAT
    [(argv, kwargs)] = ran
    assert argv == ["C:\\Windows\\System32\\netstat.exe", "-ano"]
    assert kwargs["encoding"] == "oem" and kwargs["errors"] == "replace"


def test_a_failed_netstat_reads_as_no_rows(monkeypatch):
    monkeypatch.setattr(server, "trusted_system_bin", lambda name: f"C:\\{name}.exe")
    monkeypatch.setattr(
        server,
        "subprocess",
        _SubprocessWithRun(lambda *_a, **_k: SimpleNamespace(returncode=1, stdout="x")),
    )
    assert server._netstat_lines() == []

    def boom(*_a, **_k):
        raise subprocess.TimeoutExpired("netstat", 10)

    monkeypatch.setattr(server, "subprocess", _SubprocessWithRun(boom))
    assert server._netstat_lines() == []


# --- the stop of the dev server this backend spawned ---------------------------------------


class _Child:
    """A spawned child as ``Popen`` presents it, recording what it was sent."""

    def __init__(self, pid: int, *, returncode: int | None = None, running: bool = True):
        self.pid = pid
        self.returncode = returncode
        self._running = running
        self.signals: list[int] = []
        self.killed = 0

    def poll(self):
        return None if self._running else 0

    def send_signal(self, sig: int) -> None:
        self.signals.append(sig)

    def kill(self) -> None:
        self.killed += 1


@pytest.mark.parametrize("pid", [None, 0, 1, -5, True, "4321"])
def test_no_pid_it_cannot_trust_is_signalled(monkeypatch, pid):
    sent: list[tuple] = []
    _patch_host(monkeypatch, "os", killpg=lambda *a: sent.append(a))
    child = _Child(4321)
    child.pid = pid
    assert _host.kill_own_tree(child, pid, _host.SIGTERM) is False
    assert sent == [] and child.signals == []


@posix_only
def test_posix_signals_the_childs_own_group_while_it_is_unreaped(monkeypatch):
    sent: list[tuple[int, int]] = []
    _patch_host(monkeypatch, "os", killpg=lambda pgid, sig: sent.append((pgid, sig)), getpgrp=lambda: 1)
    child = _Child(4321)
    assert _host.kill_own_tree(child, 4321, _host.SIGTERM) is True
    assert sent == [(4321, _host.SIGTERM)] and child.signals == []


@posix_only
def test_posix_never_signals_a_group_once_the_child_is_reaped(monkeypatch):
    sent: list[tuple[int, int]] = []
    _patch_host(monkeypatch, "os", killpg=lambda pgid, sig: sent.append((pgid, sig)))
    child = _Child(4321, returncode=0)
    assert _host.kill_own_tree(child, 4321, _host.SIGKILL) is False
    assert sent == [] and child.signals == []


@posix_only
@pytest.mark.parametrize("pgid", [None, 99, 1])
def test_posix_signals_the_child_alone_when_the_group_is_not_its_own(monkeypatch, pgid):
    sent: list[tuple[int, int]] = []
    _patch_host(monkeypatch, "os", killpg=lambda g, sig: sent.append((g, sig)), getpgrp=lambda: 1)
    child = _Child(4321)
    assert _host.kill_own_tree(child, pgid, _host.SIGTERM) is True
    assert sent == [] and child.signals == [_host.SIGTERM]


@posix_only
def test_posix_never_signals_this_processs_own_group(monkeypatch):
    sent: list[tuple[int, int]] = []
    _patch_host(monkeypatch, "os", killpg=lambda g, sig: sent.append((g, sig)), getpgrp=lambda: 4321)
    child = _Child(4321)
    assert _host.kill_own_tree(child, 4321, _host.SIGTERM) is True
    assert sent == [] and child.signals == [_host.SIGTERM]


def _windows(monkeypatch, taskkill: str | None, returncode: int = 0) -> list[list[str]]:
    ran: list[list[str]] = []

    def run(argv, **_kwargs):
        ran.append(argv)
        return SimpleNamespace(returncode=returncode)

    monkeypatch.setattr(_host, "IS_POSIX", False)
    monkeypatch.setattr(_host, "trusted_system_bin", lambda _name: taskkill)
    monkeypatch.setattr(
        _host, "subprocess", SimpleNamespace(run=run, SubprocessError=subprocess.SubprocessError)
    )
    return ran


def test_windows_ends_the_running_childs_tree_with_the_trusted_taskkill(monkeypatch):
    ran = _windows(monkeypatch, "C:\\Windows\\System32\\taskkill.exe")
    child = _Child(4321)
    assert _host.kill_own_tree(child, None, _host.SIGTERM) is True
    assert ran == [["C:\\Windows\\System32\\taskkill.exe", "/T", "/F", "/PID", "4321"]]
    assert child.killed == 0


def test_windows_runs_nothing_for_a_child_that_has_exited(monkeypatch):
    ran = _windows(monkeypatch, "C:\\Windows\\System32\\taskkill.exe")
    child = _Child(4321, running=False)
    assert _host.kill_own_tree(child, None, _host.SIGKILL) is False
    assert ran == [] and child.killed == 0


def test_windows_without_a_trusted_taskkill_ends_the_child_alone(monkeypatch):
    ran = _windows(monkeypatch, None)
    child = _Child(4321)
    assert _host.kill_own_tree(child, None, _host.SIGTERM) is True
    assert ran == [] and child.killed == 1


def test_windows_reports_a_failed_taskkill(monkeypatch):
    _windows(monkeypatch, "C:\\Windows\\System32\\taskkill.exe", returncode=128)
    assert _host.kill_own_tree(_Child(4321), None, _host.SIGTERM) is False


def test_the_stop_hands_over_the_spawned_child_and_its_recorded_group(monkeypatch):
    stopped: list[tuple[object, object, int]] = []
    child = _Child(4321)
    child.wait = lambda timeout=None: 0
    monkeypatch.setattr(
        server, "kill_own_tree", lambda proc, pgid, sig: stopped.append((proc, pgid, sig))
    )
    monkeypatch.setattr(server, "_stop_inject_proxy", lambda _record: None)
    monkeypatch.setitem(server._DEV_PROCS, "p-own", {"proc": child, "pgid": 4321})
    assert server._stop_dev_proc("p-own") is True
    assert stopped == [(child, 4321, server.SIGTERM)]
