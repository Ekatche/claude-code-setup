"""Stand-in for the orders API of Acme ERP, for local runs. Orders are kept in memory."""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_PORT = 8080
_ORDER_PATH = re.compile(r"/orders/([A-Za-z0-9._~-]+)")
_MAX_BODY_BYTES = 1_000_000

_orders: dict[str, dict[str, object]] = {}
_lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    """`POST /orders`, `PUT /orders/<number>` and `GET /health`."""

    def do_GET(self) -> None:
        if self.path == "/health":
            self._answer(200, {"status": "ok"})
        else:
            self._answer(404, {"error": "not_found"})

    def do_POST(self) -> None:
        if self.path != "/orders":
            self._answer(404, {"error": "not_found"})
            return
        order = self._order()
        if order is None:
            self._answer(400, {"error": "invalid_body"})
            return
        with _lock:
            number = str(len(_orders) + 1)
            while number in _orders:  # taken by an earlier PUT
                number = str(int(number) + 1)
            _orders[number] = order
        self._answer(201, {"id": number})

    def do_PUT(self) -> None:
        path = _ORDER_PATH.fullmatch(self.path)
        if path is None:
            self._answer(404, {"error": "not_found"})
            return
        order = self._order()
        if order is None:
            self._answer(400, {"error": "invalid_body"})
            return
        with _lock:
            _orders[path[1]] = order
        self._answer(200, {"id": path[1]})

    def _order(self) -> dict[str, object] | None:
        """Read the body; `None` when it is not a JSON object of a reasonable size."""
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or int(length) > _MAX_BODY_BYTES:
            return None
        try:
            body = json.loads(self.rfile.read(int(length)))
        except ValueError:
            return None
        return body if isinstance(body, dict) else None

    def _answer(self, status: int, body: dict[str, object]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    # Inside its container: compose publishes the port on the loopback of the host only.
    ThreadingHTTPServer(("0.0.0.0", _PORT), Handler).serve_forever()
