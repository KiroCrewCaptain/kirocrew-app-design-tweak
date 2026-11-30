"""Host bridge: every place this backend reaches into Kiro Crew, in one module.

The gateway spawns ``backend/server.py`` under its own interpreter (this app has
no ``requirements.txt``, so no app venv is made), so the ``kiro_crew`` package is
importable here. It is imported only for what must be the HOST's own rather than
a copy, because a copy would drift from the policy every other Kiro Crew surface
enforces, and only through two public surfaces:

- ``kiro_crew.apps.proxy_auth.verify_proxy_request``: the documented App Kit
  proxy signature check.
- ``kiro_crew.apps.backend_sdk``, the public backend SDK (App Kit level 7 and
  later), for the credential fence (``is_sensitive_path``,
  ``contains_sensitive_path``, ``DENIED_ROOT_PARTS``), the link-safe read
  (``read_bytes_nofollow``), the outbound redaction pass (``scrub_outbound``), the
  credential scanner behind the static server's refusal to serve a file that
  carries a key (``iter_credential_matches``), the security event log
  (``audit_log``), the trusted location of a system tool
  (``trusted_system_bin``), the nvm install layout (``nvm_version_bin_dirs``) and
  two predicates (``address_covers_loopback``, ``is_link_or_junction``). Each
  name is read only when the gateway's ``SDK_LEVEL`` is at least the level that
  published it.

No private ``kiro_crew`` name is reached. What used to come from the host's
platform helpers is this app's own, below: the stdlib constants, the
extended-length prefix fold, the retried rename that publishes a state file,
the parent pid of a process (for the Windows walk that proves a listener belongs
to the dev server this backend started) and the stop of that dev server's own
process tree. None of those is a security control, and the stop only ever
reaches a process this backend spawned.

Each lookup is feature-detected, and a missing one never widens access: without
the proxy check every route but ``/health`` answers 401; without the credential
fence every path is sensitive; without the safe read every read is refused;
without the redaction pass a text is withheld rather than shown unredacted;
without the credential scanner every text file reads as carrying one; without
the loopback predicate no listener is adopted; without the trusted-tool lookup
no system tool is run. ``HOST_GAPS`` names what is missing; ``/health`` reports
it so the operator sees why.

Nothing else in ``backend/`` imports ``kiro_crew`` (``tests/test_no_host_imports.py``).
"""

from __future__ import annotations

import logging
import os
import re
import signal
import subprocess
import sys
import time
from typing import Any, Iterator

HOST_GAPS: list[str] = []

# Withheld in place of a text the host could not redact. Never the text itself.
WITHHELD = "[withheld: the host redaction floor is not available to this app]"

#: The App Kit level that publishes the backend SDK package and its first names.
BACKEND_SDK_LEVEL = 7
#: The level that adds ``iter_credential_matches`` and ``DENIED_ROOT_PARTS``.
CONTENT_SDK_LEVEL = 17
#: The level that adds ``trusted_system_bin``, ``nvm_version_bin_dirs`` and
#: ``address_covers_loopback``.
HOST_TOOLS_SDK_LEVEL = 18


def _gap(name: str) -> None:
    if name not in HOST_GAPS:
        HOST_GAPS.append(name)


# --- proxy signature (public App Kit surface) ---------------------------------

try:
    from kiro_crew.apps.proxy_auth import verify_proxy_request
except Exception:  # noqa: BLE001 -- any failure to import is "absent"
    _gap("proxy_auth")

    def verify_proxy_request(header_value: str, **_kwargs: Any) -> bool:  # type: ignore[misc]
        return False


# --- the public backend SDK ----------------------------------------------------

try:
    from kiro_crew.apps import backend_sdk as _backend_sdk
except Exception:  # noqa: BLE001
    _backend_sdk = None


def _sdk(name: str, level: int) -> Any | None:
    """``name`` from the gateway's backend SDK, or ``None`` below *level* or when absent.

    The package exists from App Kit level 7 and a name added later carries its
    own level, so the package's ``SDK_LEVEL`` is checked as well as the name: a
    gateway that reports a lower level, or none, is treated as not providing it.
    """
    if _backend_sdk is None:
        return None
    sdk_level = getattr(_backend_sdk, "SDK_LEVEL", None)
    if not isinstance(sdk_level, int) or isinstance(sdk_level, bool) or sdk_level < level:
        return None
    try:
        # The package binds each name on first access, importing its submodule.
        return getattr(_backend_sdk, name)
    except Exception:  # noqa: BLE001
        return None


# --- credential fence ----------------------------------------------------------

_sdk_is_sensitive = _sdk("is_sensitive_path", BACKEND_SDK_LEVEL)
_sdk_contains_sensitive = _sdk("contains_sensitive_path", BACKEND_SDK_LEVEL)
if not (callable(_sdk_is_sensitive) and callable(_sdk_contains_sensitive)):
    _gap("sensitive_path")
    _sdk_is_sensitive = _sdk_contains_sensitive = None


def is_sensitive_path(path_str: str) -> bool:
    """Whether *path_str* lies inside a location the gateway refuses; ``True`` when unsure."""
    if _sdk_is_sensitive is None:
        return True
    try:
        return bool(_sdk_is_sensitive(path_str))
    except Exception:  # noqa: BLE001 -- a check that could not complete refuses
        return True


def path_contains_sensitive(dir_str: str) -> bool:
    """Whether a sensitive location lies under *dir_str*; ``True`` when unsure."""
    if _sdk_contains_sensitive is None:
        return True
    try:
        return bool(_sdk_contains_sensitive(dir_str))
    except Exception:  # noqa: BLE001
        return True


_sdk_denied_root_parts = _sdk("DENIED_ROOT_PARTS", CONTENT_SDK_LEVEL)
if isinstance(_sdk_denied_root_parts, (frozenset, set, tuple, list)) and all(
    isinstance(part, str) for part in _sdk_denied_root_parts
):
    DENIED_ROOT_PARTS: frozenset[str] = frozenset(_sdk_denied_root_parts)
else:
    # The host's credential dot-dir set at the commit this was ported from. Only
    # the static server's project-secret list reads it; the fence itself is the
    # two checks above, which refuse everything without the host.
    DENIED_ROOT_PARTS = frozenset({".ssh", ".aws", ".gnupg", ".kube", ".docker"})


# --- link-safe read ------------------------------------------------------------

_sdk_read = _sdk("read_bytes_nofollow", BACKEND_SDK_LEVEL)
_sdk_too_large = _sdk("FileTooLargeError", BACKEND_SDK_LEVEL)
if callable(_sdk_read) and isinstance(_sdk_too_large, type) and issubclass(
    _sdk_too_large, Exception
):
    FileTooLargeError: type[Exception] = _sdk_too_large
else:
    _gap("safe_read")
    _sdk_read = None

    class FileTooLargeError(Exception):  # type: ignore[no-redef]
        """Stands in for the host's oversize-read refusal."""


def safe_read_file_bytes_nolink(
    raw: str, *, within_root: str | None = None, max_bytes: int | None = None
) -> bytes | None:
    """The bytes of *raw* through the host's no-follow read, or ``None`` when it refuses.

    The host's ``FileTooLargeError`` propagates, as do the ``OSError`` and
    ``ValueError`` every caller already handles.
    """
    if _sdk_read is None:
        return None
    return _sdk_read(raw, within_root=within_root, max_bytes=max_bytes)


# --- redaction -----------------------------------------------------------------

_sdk_scrub = _sdk("scrub_outbound", BACKEND_SDK_LEVEL)
if not callable(_sdk_scrub):
    _gap("redaction")
    _sdk_scrub = None


def scrub_text(text: str) -> str:
    """*text* through the host's outbound redaction pass, or withheld.

    The pass is the gateway's own (``ctx.scrub``'s), through the active policy,
    so an edition companion's patterns apply. When it is absent, or raises (a
    host whose companion could not compose), the text is withheld rather than
    shown unredacted.
    """
    if not text:
        return text
    if _sdk_scrub is None:
        return WITHHELD
    try:
        scrubbed = _sdk_scrub(text).text
    except Exception:  # noqa: BLE001 -- never fall back to the raw text
        return WITHHELD
    return scrubbed if isinstance(scrubbed, str) else WITHHELD


# --- credential scan -------------------------------------------------------------

_sdk_credential_matches = _sdk("iter_credential_matches", CONTENT_SDK_LEVEL)
if callable(_sdk_credential_matches):
    iter_credential_matches = _sdk_credential_matches
else:
    _gap("credential_scan")
    _EVERYTHING = re.compile(r"[\s\S]+")

    def iter_credential_matches(text: str) -> Iterator[re.Match[str]]:  # type: ignore[misc]
        # Every non-empty text reads as one credential, so nothing textual is
        # served without the host's scanner.
        return _EVERYTHING.finditer(text[:1] if text else "")


# --- security event log -----------------------------------------------------------

_sdk_audit_log = _sdk("audit_log", BACKEND_SDK_LEVEL)
if not callable(_sdk_audit_log):
    _gap("audit_log")
    _sdk_audit_log = None

_LOCAL_AUDIT = logging.getLogger("design-tweak.audit")


def audit_event(operation: str, outcome: str, *, resources: str = "") -> None:
    """One row in the gateway's security event log, attributed to this app. Never raises.

    The writer is the backend SDK's ``audit_log()``, named by the
    ``KIROCREW_APP_NAME`` the gateway set when it spawned this process. Without
    it, or when it cannot be built, the row goes to this process's own log.
    """
    if _sdk_audit_log is not None:
        try:
            _sdk_audit_log().record(operation, outcome, resources=resources)
            return
        except Exception:  # noqa: BLE001 -- auditing must not break the request
            pass
    _LOCAL_AUDIT.info("audit %s %s %s", operation, outcome, resources)


# --- host tools -------------------------------------------------------------------

_sdk_nvm_dirs = _sdk("nvm_version_bin_dirs", HOST_TOOLS_SDK_LEVEL)
if callable(_sdk_nvm_dirs):

    def nvm_version_bin_dirs() -> tuple[str, ...]:
        try:
            return tuple(str(path) for path in _sdk_nvm_dirs())
        except Exception:  # noqa: BLE001
            return ()

else:
    _gap("nvm_layout")

    def nvm_version_bin_dirs() -> tuple[str, ...]:
        return ()


_sdk_trusted_bin = _sdk("trusted_system_bin", HOST_TOOLS_SDK_LEVEL)
if not callable(_sdk_trusted_bin):
    _gap("trusted_tools")
    _sdk_trusted_bin = None


def trusted_system_bin(name: str) -> str | None:
    """*name* from the fixed system directories the gateway trusts, or ``None``.

    ``PATH`` is never read to choose it. ``None`` means "do not run it".
    """
    if _sdk_trusted_bin is None:
        return None
    try:
        found = _sdk_trusted_bin(name)
    except Exception:  # noqa: BLE001
        return None
    return found if isinstance(found, str) and found else None


_sdk_covers_loopback = _sdk("address_covers_loopback", HOST_TOOLS_SDK_LEVEL)
if not callable(_sdk_covers_loopback):
    _gap("loopback_check")
    _sdk_covers_loopback = None


def address_covers_loopback(address: str) -> bool:
    """Whether a listener bound to *address* answers ``127.0.0.1``; ``False`` when unsure."""
    if _sdk_covers_loopback is None:
        # Claim no listener: a foreign server is then never adopted.
        return False
    try:
        return bool(_sdk_covers_loopback(address))
    except Exception:  # noqa: BLE001
        return False


_sdk_is_link = _sdk("is_link_or_junction", BACKEND_SDK_LEVEL)


def _local_is_link_or_junction(path: Any) -> bool:
    if os.path.islink(path):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    try:
        return bool(isjunction(path)) if isjunction else False
    except (OSError, ValueError):
        return False


def is_link_or_junction(path: Any) -> bool:
    """Whether *path* itself is a symlink, or a junction on Windows."""
    if callable(_sdk_is_link):
        try:
            return bool(_sdk_is_link(path))
        except Exception:  # noqa: BLE001 -- the local check answers instead
            pass
    return _local_is_link_or_junction(path)


# --- stdlib constants ---------------------------------------------------------------
#
# Stated here, not imported: each is a value of the standard library.

IS_POSIX = os.name == "posix"
IS_MACOS = sys.platform == "darwin"
SIGTERM = int(signal.SIGTERM)
# Windows has no SIGKILL; 9 keeps the forced stop distinct from the graceful one.
SIGKILL = int(getattr(signal, "SIGKILL", 9))
CREATE_NEW_PROCESS_GROUP = int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
# Keeps a console window from flashing up for a system tool run on Windows.
CREATE_NO_WINDOW = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
UTF8_TEXT: dict[str, Any] = {"text": True, "encoding": "utf-8", "errors": "replace"}


# --- paths --------------------------------------------------------------------------


def strip_extended_length_prefix(path: Any) -> Any:
    """*path* without a Windows ``\\\\?\\`` (or ``\\\\?\\UNC\\``) prefix, same type."""
    text = str(path)
    if text.startswith("\\\\?\\UNC\\"):
        return type(path)("\\\\" + text[8:])
    if text.startswith("\\\\?\\"):
        return type(path)(text[4:])
    return path


# A reader holding the destination open makes a Windows rename fail with
# PermissionError for a moment; the publish is retried for about two seconds.
_REPLACE_ATTEMPTS = 20
_REPLACE_PAUSE_S = 0.1


def replace_file(src: Any, dst: Any) -> None:
    """``os.replace(src, dst)``, retried on Windows while a reader holds *dst*.

    Only ``PermissionError`` is retried, only on Windows and only a bounded number
    of times; the last failure propagates.
    """
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if IS_POSIX or attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(_REPLACE_PAUSE_S)


# --- the dev server's own process tree -------------------------------------------------


def get_ppid(pid: int) -> int:
    """The parent pid of *pid*, or ``0`` when it cannot be read ("no parent known").

    Read for the Windows parent walk that proves a listener belongs to the dev
    server this backend spawned (``dev_preview.in_proc_tree``); POSIX proves that
    through the child's own process group instead. A ``0`` ends the walk, so a
    process whose parent cannot be read is never claimed as ours.
    """
    if type(pid) is not int or pid <= 0:
        return 0
    if os.name == "nt":
        return _windows_ppid(pid)
    try:
        with open(f"/proc/{pid}/status", encoding="ascii", errors="replace") as handle:
            for line in handle:
                if line.startswith("PPid:"):
                    value = line.split(":", 1)[1].strip()
                    return int(value) if value.isdecimal() else 0
    except OSError:
        pass
    return 0


def _windows_ppid(pid: int) -> int:
    """The parent pid of *pid* from a Toolhelp process snapshot, or ``0``."""
    try:
        import ctypes
        from ctypes import wintypes

        class _ProcessEntry32(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", ctypes.c_char * 260),
            ]

        snapshot_process = 0x00000002  # TH32CS_SNAPPROCESS
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        entry_ptr = ctypes.POINTER(_ProcessEntry32)
        kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.Process32First.argtypes = [wintypes.HANDLE, entry_ptr]
        kernel32.Process32First.restype = wintypes.BOOL
        kernel32.Process32Next.argtypes = [wintypes.HANDLE, entry_ptr]
        kernel32.Process32Next.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        snapshot = kernel32.CreateToolhelp32Snapshot(snapshot_process, 0)
        if not snapshot or snapshot == wintypes.HANDLE(-1).value:
            return 0
        try:
            entry = _ProcessEntry32()
            entry.dwSize = ctypes.sizeof(_ProcessEntry32)
            if not kernel32.Process32First(snapshot, ctypes.byref(entry)):
                return 0
            while True:
                if entry.th32ProcessID == pid:
                    return int(entry.th32ParentProcessID)
                if not kernel32.Process32Next(snapshot, ctypes.byref(entry)):
                    return 0
        finally:
            kernel32.CloseHandle(snapshot)
    except Exception:  # noqa: BLE001 -- an unreadable table claims nothing
        return 0


_TASKKILL_TIMEOUT_S = 10


def kill_own_tree(proc: Any, pgid: int | None, sig: int = SIGTERM) -> bool:
    """Stop the dev server *proc* this backend spawned, with its descendants.

    *proc* is the ``subprocess.Popen`` this process started, never a pid read
    from a listener table, a log or a request, so nothing it did not start is
    signalled.

    POSIX: the child was started with ``start_new_session``, so its process
    group is its own and *pgid*, read at spawn, equals its pid. The group is
    signalled only while the child is still unreaped (``returncode`` is
    ``None``, checked without reaping it): until then no other process can hold
    that pid, so no other group can carry that id. A recorded group that is not
    the child's own, or this process's group, is never signalled; the child
    alone is, while it is unreaped.

    Windows: ``taskkill /T /F`` on the child's pid, resolved from the fixed
    system directories, and only while the child is running (this process's
    handle on it keeps the pid from being reused). ``/T`` reaches the processes
    whose recorded parent is that pid, which Windows never clears, so an orphan
    whose dead parent once held the same pid is reached too; the host's own
    ``kill_process_tree`` has the same reach. Without a trusted ``taskkill``
    the child alone is terminated through that handle.

    Returns whether a stop was sent.
    """
    pid = getattr(proc, "pid", None)
    if type(pid) is not int or pid <= 1:
        return False
    if IS_POSIX:
        if getattr(proc, "returncode", 0) is not None:
            return False
        own_group = type(pgid) is int and pgid == pid and pgid != os.getpgrp()
        try:
            if own_group:
                os.killpg(pid, sig)
            else:
                proc.send_signal(sig)
        except (ProcessLookupError, PermissionError, OSError):
            return False
        return True
    try:
        if proc.poll() is not None:
            return False
    except Exception:  # noqa: BLE001
        return False
    taskkill = trusted_system_bin("taskkill")
    if taskkill is None:
        try:
            proc.kill()
        except OSError:
            return False
        return True
    try:
        result = subprocess.run(
            [taskkill, "/T", "/F", "/PID", str(pid)],
            capture_output=True,
            timeout=_TASKKILL_TIMEOUT_S,
            creationflags=CREATE_NO_WINDOW,
            **UTF8_TEXT,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


__all__ = [
    "BACKEND_SDK_LEVEL",
    "CONTENT_SDK_LEVEL",
    "CREATE_NEW_PROCESS_GROUP",
    "CREATE_NO_WINDOW",
    "DENIED_ROOT_PARTS",
    "FileTooLargeError",
    "HOST_GAPS",
    "HOST_TOOLS_SDK_LEVEL",
    "IS_MACOS",
    "IS_POSIX",
    "SIGKILL",
    "SIGTERM",
    "UTF8_TEXT",
    "WITHHELD",
    "address_covers_loopback",
    "audit_event",
    "get_ppid",
    "is_link_or_junction",
    "is_sensitive_path",
    "iter_credential_matches",
    "kill_own_tree",
    "nvm_version_bin_dirs",
    "path_contains_sensitive",
    "replace_file",
    "safe_read_file_bytes_nolink",
    "scrub_text",
    "strip_extended_length_prefix",
    "trusted_system_bin",
    "verify_proxy_request",
]
