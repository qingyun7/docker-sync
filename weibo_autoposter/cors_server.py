"""
Local HTTP server that adds CORS headers to all responses.

Weibo pages run on weibo.com, so browser same-origin policy blocks JavaScript
from fetching files directly from localhost. This server adds
`Access-Control-Allow-Origin: *` so page-side JS can fetch local files via
`fetch('http://127.0.0.1:<port>/filename')`.
"""

import threading
from http.server import HTTPServer, SimpleHTTPRequestHandler


class _CORSHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, directory=None, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, format, *args):
        pass  # suppress output


class CORSFileServer:
    """
    Context manager: serves `directory` over HTTP with CORS headers.

    Usage::

        with CORSFileServer(directory="/tmp/files", port=18888):
            # files are reachable at http://127.0.0.1:18888/<filename>
            ...
    """

    def __init__(self, directory: str, port: int = 18888):
        self.directory = directory
        self.port = port
        self._server = None
        self._thread = None

    def start(self):
        handler = lambda *a, **kw: _CORSHandler(*a, directory=self.directory, **kw)
        self._server = HTTPServer(("127.0.0.1", self.port), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self):
        if self._server:
            self._server.shutdown()
            self._server = None
            self._thread = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *args):
        self.stop()
