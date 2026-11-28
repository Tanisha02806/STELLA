"""Device registry: one secret token per device. Only hashes are stored."""
import argparse
import hashlib
import json
import secrets
from pathlib import Path

DEVICES_FILE = Path(__file__).resolve().parent.parent / "devices.json"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _load() -> dict:
    if DEVICES_FILE.exists():
        return json.loads(DEVICES_FILE.read_text(encoding="utf-8"))
    return {}


def _save(devices: dict) -> None:
    DEVICES_FILE.write_text(json.dumps(devices, indent=2), encoding="utf-8")


def add_device(name: str) -> str:
    """Create (or replace) a device and return its new token."""
    devices = {h: n for h, n in _load().items() if n != name}
    token = secrets.token_urlsafe(32)
    devices[_hash(token)] = name
    _save(devices)
    return token


def remove_device(name: str) -> bool:
    devices = _load()
    kept = {h: n for h, n in devices.items() if n != name}
    _save(kept)
    return len(kept) != len(devices)


def list_devices() -> list:
    return sorted(_load().values())


def authenticate(token: str):
    """Return the device name for a valid token, otherwise None."""
    return _load().get(_hash(token))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Manage Stella's devices")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_add = sub.add_parser("add", help="add a device or reset its token")
    p_add.add_argument("name")
    p_rm = sub.add_parser("remove", help="revoke a device")
    p_rm.add_argument("name")
    sub.add_parser("list", help="list devices")
    args = parser.parse_args()

    if args.cmd == "add":
        token = add_device(args.name.strip())
        print(f"Device '{args.name}' added. Its token (shown only once):\n\n{token}\n")
    elif args.cmd == "remove":
        print("Removed." if remove_device(args.name.strip()) else "No such device.")
    elif args.cmd == "list":
        print("\n".join(list_devices()) or "No devices yet.")