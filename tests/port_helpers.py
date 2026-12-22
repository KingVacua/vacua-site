"""Shared helpers for tests that start a local process on a port.

Fake HTTP servers in the suite bind port 0 and keep the socket open, so the
kernel gives each one a private port. Tests that start a subprocess cannot pass
a bound socket easily. This helper still asks the kernel for a free port, and it
also remembers every port it handed out in this process so two tests in one run
never receive the same port after the first socket closes.
"""
from __future__ import annotations

import socket
import threading

_LOCK = threading.Lock()
_USED: set[int] = set()


def free_port() -> int:
    with _LOCK:
        for _ in range(100):
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = int(sock.getsockname()[1])
            if port not in _USED:
                _USED.add(port)
                return port
    raise RuntimeError("no unused local port was found")
