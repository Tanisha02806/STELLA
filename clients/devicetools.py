"""What this device can do when Stella asks. Windows only."""
import ctypes
import difflib
import json
import os
import subprocess
import sys
import time
import urllib.parse
import webbrowser
from pathlib import Path

AVAILABLE = sys.platform == "win32"
ROOT = Path(__file__).resolve().parent.parent

if AVAILABLE:
    _user32 = ctypes.windll.user32

KEYUP = 0x0002
VK = {  # Windows virtual-key codes for the media keys
    "mute": 0xAD, "down": 0xAE, "up": 0xAF,
    "next": 0xB0, "previous": 0xB1, "stop": 0xB2, "play_pause": 0xB3,
}

# What Stella is allowed to open. Add your own in apps.json (see the notes below).
DEFAULT_APPS = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "settings": "ms-settings:",
    "task manager": "taskmgr.exe",
    "snipping tool": "snippingtool.exe",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "chrome": "chrome",
    "google chrome": "chrome",
    "word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
    "spotify": "spotify:",
}

_files = None  # the file tools (devicefiles.py), loaded at the bottom of this file


class ActionError(Exception):
    """A problem worth telling the user about in plain words."""


def _int(value, low, high, default=None):
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        if default is None:
            raise ActionError("That needs to be a number.")
        number = default
    return max(low, min(high, number))


def _press(key: str, times: int = 1) -> None:
    for _ in range(times):
        _user32.keybd_event(VK[key], 0, 0, 0)
        _user32.keybd_event(VK[key], 0, KEYUP, 0)
        time.sleep(0.012)


# ---------- volume and media ----------
def set_volume(args):
    percent = _int(args.get("percent"), 0, 100)
    _press("down", 52)  # each press is about 2 percent, so this certainly reaches zero
    _press("up", round(percent / 2))
    return {"volume_percent_approx": percent}


def change_volume(args):
    direction = str(args.get("direction", "")).lower()
    if direction not in ("up", "down"):
        raise ActionError("The direction has to be up or down.")
    amount = _int(args.get("amount", 10), 2, 100, default=10)
    _press(direction, max(1, round(amount / 2)))
    return {"changed": direction, "by_percent_approx": amount}


def media_control(args):
    action = str(args.get("action", "")).lower()
    if action not in ("play_pause", "next", "previous", "stop"):
        raise ActionError("I can play or pause, skip to the next or previous track, or stop.")
    _press(action)
    return {"done": action}


# ---------- apps and websites ----------
def _norm(name) -> str:
    name = " ".join(str(name or "").lower().split())
    for prefix in ("the ", "my "):
        if name.startswith(prefix):
            name = name[len(prefix):]
    for suffix in (" app", " application", " program"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    return name


def _apps() -> dict:
    apps = dict(DEFAULT_APPS)
    path = ROOT / "apps.json"
    if path.exists():
        try:
            for name, target in json.loads(path.read_text(encoding="utf-8")).items():
                apps[_norm(name)] = str(target)
        except Exception:
            pass  # a broken apps.json must never break Stella
    return apps


def open_app(args):
    wanted = _norm(args.get("name"))
    if not wanted:
        raise ActionError("Which app should I open?")
    apps = _apps()
    key = wanted if wanted in apps else None
    if key is None:
        close = difflib.get_close_matches(wanted, list(apps), n=1, cutoff=0.75)
        key = close[0] if close else None
    if key is None:
        raise ActionError(
            f"'{wanted}' isn't on my list of apps. I can open: {', '.join(sorted(apps))}."
        )
    try:
        os.startfile(apps[key])
    except OSError:
        raise ActionError(f"I couldn't open {key}. It may not be installed.")
    return {"opened": key}


def open_website(args):
    url = str(args.get("url", "")).strip()
    if not url:
        raise ActionError("Which website?")
    if "://" not in url:
        url = "https://" + url
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https") or "." not in parts.netloc or " " in url:
        raise ActionError("That doesn't look like a normal web address.")
    webbrowser.open(url)
    return {"opened": parts.netloc}


# ---------- brightness ----------
def _powershell(script: str) -> str:
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if done.returncode != 0:
        raise ActionError("This screen doesn't allow brightness control. External monitors usually don't.")
    return done.stdout.strip()


def _get_brightness() -> int:
    out = _powershell(
        "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness "
        "| Select-Object -First 1).CurrentBrightness"
    )
    try:
        return int(out.splitlines()[0])
    except (ValueError, IndexError):
        raise ActionError("I couldn't read the screen brightness. This screen may not support it.")


def _set_brightness(percent: int) -> None:
    _powershell(
        "Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods "
        f"| Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={percent}}} "
        "| Out-Null"
    )


def set_brightness(args):
    percent = _int(args.get("percent"), 5, 100)  # never fully black, so the screen can't be lost
    _set_brightness(percent)
    return {"brightness_percent": percent}


def change_brightness(args):
    direction = str(args.get("direction", "")).lower()
    if direction not in ("up", "down"):
        raise ActionError("The direction has to be up or down.")
    amount = _int(args.get("amount", 10), 1, 100, default=10)
    current = _get_brightness()
    new = max(5, min(100, current + amount if direction == "up" else current - amount))
    _set_brightness(new)
    return {"brightness_percent": new}


# ---------- folders ----------
FOLDER_ALIASES = {
    "pictures": ["pictures", "images", "image", "photos", "photo", "pics"],
    "documents": ["documents", "document", "docs"],
    "downloads": ["downloads", "download"],
    "desktop": ["desktop"],
    "music": ["music", "songs"],
    "videos": ["videos", "video", "movies"],
}


def _folders() -> dict:
    home = Path.home()
    found = {}
    for key in FOLDER_ALIASES:
        for base in (home, home / "OneDrive"):  # Documents and Pictures are often inside OneDrive
            if (base / key.capitalize()).is_dir():
                found[key] = base / key.capitalize()
                break
    path = ROOT / "folders.json"  # your own extra folders, same idea as apps.json
    if path.exists():
        try:
            for name, target in json.loads(path.read_text(encoding="utf-8")).items():
                if Path(target).is_dir():
                    found[_norm(name)] = Path(target)
        except Exception:
            pass  # a broken folders.json must never break Stella
    return found


def open_folder(args):
    wanted = _norm(args.get("name"))
    for suffix in (" folder", " directory"):
        if wanted.endswith(suffix):
            wanted = wanted[: -len(suffix)]
    if not wanted:
        raise ActionError("Which folder should I open?")
    folders = _folders()
    key = next((name for name, aliases in FOLDER_ALIASES.items() if wanted in aliases), None)
    if key is None and wanted in folders:
        key = wanted
    if key is None:
        close = difflib.get_close_matches(wanted, list(folders), n=1, cutoff=0.75)
        key = close[0] if close else None
    if key is None or key not in folders:
        raise ActionError(f"'{wanted}' isn't a folder I can open. I can open: {', '.join(sorted(folders))}.")
    os.startfile(str(folders[key]))
    return {"opened": key}


# ---------- Chrome profiles (your different Google accounts) ----------
def _chrome_profiles() -> dict:
    """Chrome's own list of profiles: folder name -> details such as name and email."""
    state = Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data" / "Local State"
    try:
        return json.loads(state.read_text(encoding="utf-8"))["profile"]["info_cache"]
    except Exception:
        return {}


def _chrome_exe():
    import shutil

    found = shutil.which("chrome")
    if found:
        return found
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            path = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if path.exists():
                return str(path)
    return None


def open_chrome_profile(args):
    wanted = _norm(args.get("name"))
    for word in ("google", "account", "chrome", "profile", "gmail", "email"):
        wanted = " ".join(w for w in wanted.split() if w != word)
    if len(wanted) < 3:
        raise ActionError("Which account should I open?")
    profiles = _chrome_profiles()
    if not profiles:
        raise ActionError("I couldn't find your Chrome profiles. Is Chrome installed and signed in?")
    folder = None
    for directory, info in profiles.items():
        labels = [str(info.get(k) or "").lower() for k in ("name", "gaia_name", "user_name")]
        if any(wanted in label for label in labels if label):
            folder = directory
            break
    if folder is None:
        names = sorted({str(i.get("name") or d) for d, i in profiles.items()})
        raise ActionError(f"I couldn't match '{wanted}' to a Chrome profile. Your profiles are: {', '.join(names)}.")
    chrome = _chrome_exe()
    if not chrome:
        raise ActionError("I couldn't find Chrome on this PC.")
    command = [chrome, f"--profile-directory={folder}"]
    url = str(args.get("url") or "").strip()
    if url:
        if "://" not in url:
            url = "https://" + url
        parts = urllib.parse.urlparse(url)
        if parts.scheme not in ("http", "https") or "." not in parts.netloc or " " in url:
            raise ActionError("That doesn't look like a normal web address.")
        command.append(url)
    subprocess.Popen(command)
    return {"opened_profile": str(profiles[folder].get("name") or folder)}


# ---------- power ----------
def lock_screen(args):
    if not _user32.LockWorkStation():
        raise ActionError("Windows wouldn't lock the screen.")
    return {"locked": True}


def power(args):
    action = str(args.get("action", "")).lower()
    flags = {"shutdown": "/s", "restart": "/r"}
    if action not in flags:
        raise ActionError("I can shut down or restart.")
    subprocess.run(
        ["shutdown", flags[action], "/t", "15", "/c", f"Stella: {action} in 15 seconds"],
        check=True,
        capture_output=True,
    )
    return {"started": action, "seconds_until_it_happens": 15, "can_be_cancelled": True}


def cancel_power(args):
    done = subprocess.run(["shutdown", "/a"], capture_output=True, text=True)
    if done.returncode != 0:
        raise ActionError("There is no shutdown in progress to cancel.")
    return {"cancelled": True}


ACTIONS = {
    "set_volume": set_volume,
    "change_volume": change_volume,
    "media_control": media_control,
    "open_app": open_app,
    "open_website": open_website,
    "lock_screen": lock_screen,
    "power": power,
    "cancel_power": cancel_power,
    "set_brightness": set_brightness,
    "change_brightness": change_brightness,
    "open_folder": open_folder,
    "open_chrome_profile": open_chrome_profile,
}


def confirmation(action: str, args: dict):
    """Return a question to ask the user out loud first, or None if no confirmation is needed."""
    if _files is not None:
        asked = _files.confirmation(action, args)
        if asked:
            return asked
    if action == "power":
        verb = {"shutdown": "shut down", "restart": "restart"}.get(str(args.get("action", "")).lower())
        if verb:
            return f"Do you want me to {verb} the PC in fifteen seconds? Say yes to confirm."
    return None


def execute(action: str, args: dict) -> dict:
    """Run an action. Always returns a dict, with an 'error' entry when something went wrong."""
    fn = ACTIONS.get(action)
    if fn is None:
        return {"error": f"This device doesn't know how to do '{action}'."}
    try:
        return fn(args or {})
    except ActionError as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


# ---------- file tools (clients/devicefiles.py) ----------
# This must stay at the very end, and not indented, so it runs when the file is loaded.
try:
    import devicefiles as _files

    ACTIONS.update(_files.ACTIONS)
except Exception as _error:  # a broken file feature must never break the rest of Stella
    _files = None
    print(f"[file tools unavailable: {_error}]")