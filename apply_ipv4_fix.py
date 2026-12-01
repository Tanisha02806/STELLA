"""Applies the IPv4 fix to Stella. Run once from the project folder."""
from pathlib import Path

NETFIX = '''"""Make Python use IPv4 only.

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
'''

for folder in ("core", "clients"):
    path = Path(folder) / "netfix.py"
    path.write_text(NETFIX, encoding="utf-8")
    print(f"wrote {path}")

LINE = "import netfix  # noqa: F401\n"
for name in ("core/server.py", "clients/voice_client.py", "clients/pc_client.py"):
    path = Path(name)
    if not path.exists():
        print(f"skipped {name} (not found)")
        continue
    text = path.read_text(encoding="utf-8")
    if "import netfix" in text:
        print(f"already done: {name}")
        continue
    path.write_text(LINE + text, encoding="utf-8")
    print(f"patched {name}")