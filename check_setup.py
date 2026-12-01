import importlib
import sys
from pathlib import Path

sys.path.insert(0, "core")
sys.path.insert(0, "clients")


def has(path, text):
    p = Path(path)
    return p.exists() and text in p.read_text(encoding="utf-8", errors="ignore")


checks = [
    ("core/tools_pc.py exists", Path("core/tools_pc.py").exists()),
    ("core/runtime.py has device_call", has("core/runtime.py", "def device_call")),
    ("core/server.py can send device requests", has("core/server.py", "device_request")),
    ("core/personality.py has the computer-control rules", has("core/personality.py", "Controlling the computer")),
    ("clients/devicetools.py exists", Path("clients/devicetools.py").exists()),
    ("clients/voice_client.py handles device requests", has("clients/voice_client.py", "handle_device_request")),
    ("clients/voice_client.py declares device_actions", has("clients/voice_client.py", '"device_actions"')),
]
for name, ok in checks:
    print(("OK       " if ok else "MISSING  ") + name)
print()

import tool_registry  # noqa: E402

for f in sorted(Path("core").glob("tools_*.py")):
    try:
        importlib.import_module(f.stem)
    except Exception as e:
        print(f"LOAD ERROR in {f.name}: {type(e).__name__}: {e}")

wanted = [
    "set_volume", "change_volume", "media_control", "open_app",
    "open_website", "lock_screen", "shutdown_or_restart", "cancel_shutdown",
]
missing = [n for n in wanted if n not in tool_registry.names()]
print("Device tools registered:", "all 8" if not missing else f"MISSING {missing}")

try:
    import devicetools

    print("devicetools imports fine, AVAILABLE =", devicetools.AVAILABLE)
except Exception as e:
    print(f"devicetools failed to import: {type(e).__name__}: {e}")