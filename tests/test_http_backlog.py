"""The tests' own web servers let many connections wait (tests/conftest.py)."""

import http.server
import socket


def test_a_server_that_accepts_nothing_yet_lets_many_connections_wait():
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler) as server:
        assert server.request_queue_size == 128
        waiting = []
        try:
            for _ in range(40):  # nothing calls accept: each stays in the queue
                waiting.append(socket.create_connection(server.server_address, timeout=5))
        finally:
            for s in waiting:
                s.close()
        assert len(waiting) == 40
