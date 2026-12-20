"""Process-isolated local wx WebViews for out-of-process KiCad plugins.

WebView2's default python.exe profile collides across plugin processes. Keep
one private profile for the lifetime of each process, shared by its views:
Edge creates its child environment asynchronously after WebView.New returns.
"""
from __future__ import annotations
import atexit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import secrets
import shutil
import sys
import tempfile
import threading

_profile = None
_profile_pid = None
_lock = threading.Lock()


def prepare_profile():
    """Select a writable, private per-process WebView2 data directory."""
    global _profile, _profile_pid
    if sys.platform != 'win32':
        return None
    with _lock:
        if _profile is None or _profile_pid != os.getpid():
            _profile = tempfile.mkdtemp(prefix='wayricad-webview-')
            _profile_pid = os.getpid()
            directory = _profile
            atexit.register(lambda: shutil.rmtree(directory, ignore_errors=True))
        # Do not restore early: WebView2 reads this during async creation.
        os.environ['WEBVIEW2_USER_DATA_FOLDER'] = _profile
        return Path(_profile)


def new_webview(parent, **kwargs):
    """Create a native view without sharing another plugin process's profile."""
    prepare_profile()
    import wx.html2 as html2
    backend = kwargs.pop('backend', html2.WebViewBackendEdge if sys.platform == 'win32' else html2.WebViewBackendDefault)
    if not html2.WebView.IsBackendAvailable(backend):
        raise RuntimeError('The native browser runtime is unavailable. On Windows install Microsoft Edge WebView2 Runtime.')
    return html2.WebView.New(parent, backend=backend, **kwargs)


def try_new_webview(parent, **kwargs):
    """Return (view, reason) so optional previews cannot disable core tools."""
    try:
        return new_webview(parent, **kwargs), ''
    except Exception as exc:
        advice = ('Install Microsoft Edge WebView2 Runtime.' if sys.platform == 'win32'
                  else 'Install your system wxPython WebKit browser runtime.')
        return None, 'Native visual preview unavailable. '+advice+' Tables and exports remain available. '+str(exc)


class LocalHtmlServer:
    """Loopback HTTP server for large HTML/WebGL documents (avoids WebView2's 2 MiB SetPage limit)."""

    def __init__(self, initial_html: str | bytes = ''):
        self._lock = threading.Lock()
        self._token = secrets.token_urlsafe(16)
        self._version = 0
        self._payload = self._encode(initial_html)
        self._closed = False
        owner = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path = self.path.split('?', 1)[0]
                if path != f'/{owner._token}/index.html':
                    self.send_error(404)
                    return
                with owner._lock:
                    data = owner._payload
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def log_message(self, format, *args):
                return

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        self._server.daemon_threads = True
        self._port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        atexit.register(self.close)

    @staticmethod
    def _encode(html: str | bytes) -> bytes:
        return html if isinstance(html, bytes) else str(html).encode('utf-8')

    @property
    def url(self) -> str:
        with self._lock:
            ver = self._version
        return f'http://127.0.0.1:{self._port}/{self._token}/index.html?v={ver}'

    def update(self, html: str | bytes) -> str:
        with self._lock:
            self._payload = self._encode(html)
            self._version += 1
            ver = self._version
        return f'http://127.0.0.1:{self._port}/{self._token}/index.html?v={ver}'

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass
