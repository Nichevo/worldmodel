"""Shared by every test folder: no test may reach the internet.

Tests stand in for outside sites with saved files and fakes. A few background jobs that the app
starts (collectors, warm-ups) could still reach a real site while a test runs, which made the run
slower on GitHub's machines (and longer still on Windows) and its outcome depend on outside sites.
Here any connection to a machine other than this one fails at once, as if offline.
Set WORLDMODEL_TEST_NETWORK=1 to allow the internet (for a one-off check by hand).
"""

import os
import socket


_LOCAL = {"127.0.0.1", "::1", "localhost", "0.0.0.0", ""}


def _is_local(host) -> bool:
    if not isinstance(host, str):  # a Unix socket path in bytes
        return True
    return host in _LOCAL or host.startswith("127.") or host.startswith("/")


def pytest_configure(config):
    """Put in place before any test module is imported, and left in place until the run ends:
    background threads the app starts can outlive the test that started them."""
    if os.environ.get("WORLDMODEL_TEST_NETWORK") == "1":
        return
    real_gai, real_connect, real_connect_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex

    def getaddrinfo(host, *a, **k):
        if not _is_local(host):
            raise socket.gaierror(socket.EAI_NONAME, f"no internet in tests ({host})")
        return real_gai(host, *a, **k)

    def connect(self, addr, *a):
        if isinstance(addr, tuple) and not _is_local(addr[0]):
            raise OSError(f"no internet in tests ({addr[0]})")
        return real_connect(self, addr, *a)

    def connect_ex(self, addr, *a):
        if isinstance(addr, tuple) and not _is_local(addr[0]):
            return 101  # ENETUNREACH
        return real_connect_ex(self, addr, *a)

    socket.getaddrinfo = getaddrinfo
    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
