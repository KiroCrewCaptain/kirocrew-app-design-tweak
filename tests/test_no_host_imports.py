"""What the backend takes from Kiro Crew, pinned.

A private ``kiro_crew`` import pins the app to one wheel's module layout, and the
first release that moves that module would break every installed copy at
start-up. So no backend module but ``backend/_host.py`` imports ``kiro_crew``, and
that one reaches only two public surfaces: the App Kit proxy signature check
(``kiro_crew.apps.proxy_auth``) and the public backend SDK
(``kiro_crew.apps.backend_sdk``). Every import there sits in a ``try`` whose
``except Exception`` leaves a refusing stand-in, and every backend SDK name it
reads is pinned below with the App Kit level it is read at, so a new reach into
the host changes this table in review.
"""

from __future__ import annotations

import ast
import os
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"

PINNED = {
    "kiro_crew.apps.proxy_auth": {"verify_proxy_request"},
    "kiro_crew.apps": {"backend_sdk"},
}

#: Every backend SDK name ``_host._sdk`` reads, with the level constant it is read at.
SDK_NAMES = {
    "DENIED_ROOT_PARTS": "CONTENT_SDK_LEVEL",
    "FileTooLargeError": "BACKEND_SDK_LEVEL",
    "address_covers_loopback": "HOST_TOOLS_SDK_LEVEL",
    "audit_log": "BACKEND_SDK_LEVEL",
    "contains_sensitive_path": "BACKEND_SDK_LEVEL",
    "is_link_or_junction": "BACKEND_SDK_LEVEL",
    "is_sensitive_path": "BACKEND_SDK_LEVEL",
    "iter_credential_matches": "CONTENT_SDK_LEVEL",
    "nvm_version_bin_dirs": "HOST_TOOLS_SDK_LEVEL",
    "read_bytes_nofollow": "BACKEND_SDK_LEVEL",
    "scrub_outbound": "BACKEND_SDK_LEVEL",
    "trusted_system_bin": "HOST_TOOLS_SDK_LEVEL",
}


def _sdk_reads(path: Path) -> dict[str, str]:
    """``{name: level constant}`` for every ``_sdk("name", LEVEL)`` call in *path*."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_sdk"
            and len(node.args) == 2
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[1], ast.Name)
        ):
            out[node.args[0].value] = node.args[1].id
    return out


def _host_imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] == "kiro_crew"]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module.split(".")[0] == "kiro_crew":
                found.append(node.module)
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            if name in {"import_module", "__import__"} and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    if arg.value.split(".")[0] == "kiro_crew":
                        found.append(arg.value)
    return found


def _guarded_host_imports(path: Path) -> dict[str, set[str]]:
    """``{module: names}`` for every ``from kiro_crew... import`` under a guarding try."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    out: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        broad = any(
            isinstance(h.type, ast.Name) and h.type.id == "Exception" for h in node.handlers
        )
        for stmt in node.body:
            if isinstance(stmt, ast.ImportFrom) and (stmt.module or "").startswith("kiro_crew"):
                assert broad, f"{stmt.module} is imported outside an `except Exception` guard"
                out.setdefault(stmt.module or "", set()).update(a.name for a in stmt.names)
    return out


class TestNoHostImports(unittest.TestCase):
    def test_only_the_host_bridge_imports_kiro_crew(self) -> None:
        files = sorted(BACKEND.rglob("*.py"))
        self.assertTrue(files, "no backend modules found")
        for path in files:
            with self.subTest(module=path.relative_to(BACKEND.parent).as_posix()):
                if path.name == "_host.py":
                    self.assertTrue(_host_imports(path))
                else:
                    self.assertEqual(_host_imports(path), [])

    def test_every_host_import_is_guarded_and_pinned(self) -> None:
        bridge = BACKEND / "_host.py"
        guarded = _guarded_host_imports(bridge)
        self.assertEqual(guarded, PINNED)
        # Nothing reaches the host outside those guarded statements.
        self.assertEqual(set(_host_imports(bridge)), set(PINNED))

    def test_every_backend_sdk_name_is_pinned_with_its_level(self) -> None:
        self.assertEqual(_sdk_reads(BACKEND / "_host.py"), SDK_NAMES)

    @unittest.skipUnless(os.environ.get("KIROCREW_SRC"), "needs the real host")
    def test_each_backend_sdk_name_is_public_at_the_level_it_is_read_at(self) -> None:
        from backend import _host
        from kiro_crew.apps import backend_sdk

        for name, constant in SDK_NAMES.items():
            with self.subTest(name=name):
                self.assertIn(name, backend_sdk.__all__)
                published = backend_sdk._EXPORT_LEVELS.get(name, backend_sdk.BACKEND_SDK_LEVEL)
                self.assertEqual(getattr(_host, constant), published)

    def test_the_scan_sees_each_import_form(self) -> None:
        source = (
            "import kiro_crew\n"
            "import kiro_crew.apps as a\n"
            "from kiro_crew.executors import run_in_embed_pool\n"
            "import importlib\n"
            "importlib.import_module('kiro_crew.embeddings')\n"
            "__import__('kiro_crew')\n"
            "from . import kiro_crew_like\n"
            "import kiro_crewish\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.py"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(
                _host_imports(path),
                [
                    "kiro_crew",
                    "kiro_crew.apps",
                    "kiro_crew.executors",
                    "kiro_crew.embeddings",
                    "kiro_crew",
                ],
            )


if __name__ == "__main__":
    unittest.main()
