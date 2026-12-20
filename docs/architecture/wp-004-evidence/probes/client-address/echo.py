# SPDX-License-Identifier: AGPL-3.0-only
"""Probe upstream: answers with the peer address and the forwarding headers it received."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Echo(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = json.dumps(
            {
                "peer": self.client_address[0],
                "x_forwarded_for": self.headers.get_all("X-Forwarded-For"),
                "x_aegis_client_ip": self.headers.get_all("X-Aegis-Client-Ip"),
            },
            sort_keys=True,
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


ThreadingHTTPServer(("0.0.0.0", 8000), Echo).serve_forever()  # probe network only
