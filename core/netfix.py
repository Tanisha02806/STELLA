"""Make Python use IPv4 only.

On some networks (including this one) hostnames resolve to made-up IPv6 addresses
starting with 64:ff9b:: that never connect. Python tries each one and waits for it to
time out before reaching the IPv4 address that works, which looks like a freeze.
Set STELLA_FORCE_IPV4=0 in .env to turn this off.
"""
import os
import socket

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

if os.getenv("STELLA_FORCE_IPV4", "1").strip() != "0":
    _real_getaddrinfo = socket.getaddrinfo

    def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        if family in (0, socket.AF_UNSPEC):
            family = socket.AF_INET
        return _real_getaddrinfo(host, port, family, type, proto, flags)

    socket.getaddrinfo = _ipv4_getaddrinfo
