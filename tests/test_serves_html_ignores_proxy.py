"""The dev-server HTML probe talks to the loopback port, never to a proxy.

``serves_html`` asks ``http://127.0.0.1:<port>/`` whether it answers HTML. The
relay beside it (``DevProxyHandlerBase``) opens ``http.client.HTTPConnection``,
which never reads proxy settings. The probe used ``urllib.request.urlopen``,
which does: with ``http_proxy`` set and ``no_proxy=localhost`` (the common
corporate pair; ``no_proxy`` matches the host string, so ``127.0.0.1`` is not
covered), the probe went to the proxy and graded the proxy's answer.
"""

from __future__ import annotations

import http.server
import socket
import threading
import urllib.request

import pytest

from backend import server


class _Html(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = b"<!doctype html><title>dev</title>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        return None


class _Json(_Html):
    def do_GET(self):  # noqa: N802
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _ProxyErrorPage(_Html):
    """A forward proxy that cannot reach the target: an HTML 502 page."""

    hits: list[str] = []

    def do_GET(self):  # noqa: N802
        type(self).hits.append(self.path)
        body = b"<html><body>ERROR: The requested URL could not be retrieved</body></html>"
        self.send_response(502)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


_PROXY_VARS = (
    "http_proxy",
    "HTTP_PROXY",
    "https_proxy",
    "HTTPS_PROXY",
    "all_proxy",
    "ALL_PROXY",
    "no_proxy",
    "NO_PROXY",
)


@pytest.fixture(autouse=True)
def _fresh_default_opener(monkeypatch):
    # ``urlopen`` builds its module-level opener, and reads the proxy variables,
    # on its first call. The fixed probe never uses that opener, but the old one
    # did: dropping it keeps these tests failing on the old code even when an
    # earlier test already cached a proxy-free opener.
    monkeypatch.setattr(urllib.request, "_opener", None)
    monkeypatch.setattr(_ProxyErrorPage, "hits", [])


@pytest.fixture
def serve():
    started = []

    def _start(handler):
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        started.append(httpd)
        return httpd.server_address[1]

    yield _start
    for httpd in started:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture
def refusing_port():
    """A loopback port that refuses connections: bound, never listening, held for the test."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        yield sock.getsockname()[1]


def _set_proxy(monkeypatch, proxy_url):
    for name in _PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("http_proxy", proxy_url)
    monkeypatch.setenv("HTTP_PROXY", proxy_url)
    monkeypatch.setenv("no_proxy", "localhost")
    monkeypatch.setenv("NO_PROXY", "localhost")


def test_json_listener_is_not_html_behind_a_proxy(monkeypatch, serve):
    """An HTML error page from the proxy must not make a JSON API on loopback read as HTML."""
    api_port = serve(_Json)
    proxy_port = serve(_ProxyErrorPage)
    _set_proxy(monkeypatch, f"http://127.0.0.1:{proxy_port}")

    assert server._serves_html(api_port) is False
    assert _ProxyErrorPage.hits == []


def test_html_dev_server_is_found_with_an_unreachable_proxy(monkeypatch, serve, refusing_port):
    """Off the corporate network the proxy refuses; the dev server must still read HTML."""
    dev_port = serve(_Html)
    _set_proxy(monkeypatch, f"http://127.0.0.1:{refusing_port}")

    assert server._serves_html(dev_port) is True


@pytest.mark.parametrize("proxy", ["error-page", "refused"])
def test_start_dev_server_adopts_the_running_dev_server_behind_a_proxy(
    monkeypatch, serve, refusing_port, tmp_path, proxy
):
    """Start dev server adopts the one HTML listener in the folder (``auto_dev_server``).

    Both proxies must give the same answer, the running dev server. Before the fix
    they broke it two ways: the error page made the JSON API read as HTML too, so
    nothing was adopted, and the refusal made the dev server read as not HTML.
    """
    dev_port = serve(_Html)
    api_port = serve(_Json)
    proxy_port = serve(_ProxyErrorPage) if proxy == "error-page" else refusing_port
    _set_proxy(monkeypatch, f"http://127.0.0.1:{proxy_port}")
    monkeypatch.setattr(server, "_loopback_listeners", lambda: {dev_port: 101, api_port: 102})
    monkeypatch.setattr(server, "_cwd_for_pids", lambda pids: {pid: str(tmp_path) for pid in pids})

    assert server._auto_dev_server(tmp_path) == f"http://localhost:{dev_port}"
    assert _ProxyErrorPage.hits == []


def test_no_proxy_set_still_probes_directly(monkeypatch, serve):
    """Unchanged without a proxy: HTML is HTML and JSON is not."""
    for name in _PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    assert server._serves_html(serve(_Html)) is True
    assert server._serves_html(serve(_Json)) is False
