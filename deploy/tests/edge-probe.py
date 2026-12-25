# SPDX-License-Identifier: AGPL-3.0-only
"""TEST PROBE (deployment suite, PO-006): stands in for the app on the edge network under the
service name ``app`` and answers every request with the TCP peer it saw and every
``X-Aegis-Client-Ip`` / ``X-Forwarded-For`` value it received, as JSON. Standard library only."""

import http.server
import ipaddress
import json
import socket
import socketserver


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # http.server API
        peer = ipaddress.ip_address(self.client_address[0])
        if isinstance(peer, ipaddress.IPv6Address) and peer.ipv4_mapped is not None:
            peer = peer.ipv4_mapped
        body = json.dumps(
            {
                "peer": str(peer),
                "client_ip": self.headers.get_all("X-Aegis-Client-Ip") or [],
                "xff": self.headers.get_all("X-Forwarded-For") or [],
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = True

    def server_bind(self) -> None:
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


try:  # dual stack where the container has IPv6, IPv4 otherwise
    Server.address_family = socket.AF_INET6
    server = Server(("::", 8000), Handler)
except OSError:
    Server.address_family = socket.AF_INET
    server = Server(("0.0.0.0", 8000), Handler)  # inside the internal edge network
server.serve_forever()
