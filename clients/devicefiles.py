"""Finding, reading, moving and renaming files in the folders Stella is allowed to use. Windows only.

Rules that cannot be talked around:
- Only files inside the allowed folders (Documents, Downloads, Desktop, Pictures, Music, Videos,
  plus anything in folders.json) can be touched. Paths are resolved first, so .. tricks and shortcuts fail.
- Stella's own project folder is off limits.
- Only plain text files can be read, and files with private-looking names never are.
- Moving and renaming ask the user out loud first. There is no delete.
"""
import difflib
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

import devicetools as dt

ActionError = dt.ActionError

SKIP_DIRS = {".git", "node_modules", "__pycache__", "venv", ".venv", "$recycle.bin"}
TEXT_EXT = {
    ".txt", ".md", ".csv", ".json", ".log", ".py", ".js", ".ts", ".html", ".css", ".xml",
    ".yaml", ".yml", ".ini", ".cfg", ".tex", ".sql", ".java", ".c", ".cpp", ".h",
}
SENSITIVE = re.compile(
    r"password|passwd|secret|token|credential|\.env$|id_rsa|\.pem$|\.key$|wallet|seed",
    re.IGNORECASE,
)
RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
MAX_RESULTS = 10
SCAN_SECONDS = 6
MAX_READ_CHARS = 4000
MAX_READ_BYTES = 2_000_000


def _roots() -> dict:
    return {key: path.resolve() for key, path in dt._folders().items()}


def _inside(path: Path) -> Path:
    """The resolved path, if it lies inside an allowed folder. Raises otherwise."""
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        raise ActionError("That isn't a valid path.")
    own = dt.ROOT.resolve()
    if resolved == own or own in resolved.parents:
        raise ActionError("That's part of my own files, so I'll leave it alone.")
    for root in _roots().values():
        if resolved == root or root in resolved.parents:
            return resolved
    raise ActionError("That's outside the folders I'm allowed to use.")


def _file_arg(args) -> Path:
    text = str(args.get("path") or "").strip().strip('"')
    if not text:
        raise ActionError("Which file do you mean?")
    path = _inside(Path(text))
    if not path.is_file():
        raise ActionError("I couldn't find that file. It may have been moved.")
    return path


def _folder_key(name, folders):
    wanted = dt._norm(name)
    for suffix in (" folder", " directory"):
        if wanted.endswith(suffix):
            wanted = wanted[: -len(suffix)]
    key = next((k for k, aliases in dt.FOLDER_ALIASES.items() if wanted in aliases), None)
    if key is None and wanted in folders:
        key = wanted
    if key is None:
        close = difflib.get_close_matches(wanted, list(folders), n=1, cutoff=0.75)
        key = close[0] if close else None
    return key if key in folders else None


# ---------- finding and reading ----------
def find_files(args):
    words = [w for w in re.findall(r"[a-z0-9]+", str(args.get("query", "")).lower()) if len(w) > 1]
    if not words:
        raise ActionError("What should I look for?")
    roots = _roots()
    only = str(args.get("folder") or "").strip()
    if only:
        key = _folder_key(only, roots)
        if key is None:
            raise ActionError(f"I can search in: {', '.join(sorted(roots))}.")
        roots = {key: roots[key]}

    own = dt.ROOT.resolve()
    deadline = time.monotonic() + SCAN_SECONDS
    found, timed_out = [], False
    for root in roots.values():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d for d in dirnames
                if d.lower() not in SKIP_DIRS and not d.startswith(".") and Path(dirpath, d) != own
            ]
            for filename in filenames:
                low = filename.lower()
                if all(w in low for w in words):
                    full = Path(dirpath, filename)
                    try:
                        stat = full.stat()
                    except OSError:
                        continue
                    found.append((stat.st_mtime, full, root, stat.st_size))
            if time.monotonic() > deadline:
                timed_out = True
                break
        if timed_out:
            break

    found.sort(key=lambda item: item[0], reverse=True)
    files = []
    for mtime, full, root, size in found[:MAX_RESULTS]:
        rel = full.parent.relative_to(root)
        files.append({
            "name": full.name,
            "where": root.name if str(rel) == "." else f"{root.name}\\{rel}",
            "path": str(full),
            "size_kb": max(1, round(size / 1024)),
            "modified": datetime.fromtimestamp(mtime).strftime("%d %b %Y"),
        })
    result = {"files": files, "found": len(found)}
    if len(found) > MAX_RESULTS:
        result["note"] = f"Showing the {MAX_RESULTS} most recently changed."
    if timed_out:
        result["note"] = "I stopped searching after a few seconds, so there may be more."
    return result


def read_file(args):
    path = _file_arg(args)
    if SENSITIVE.search(path.name):
        raise ActionError("That looks like a private file, so I won't read it.")
    if path.suffix.lower() not in TEXT_EXT:
        raise ActionError(f"I can only read plain text files for now, not {path.suffix or 'this kind of'} files.")
    if path.stat().st_size > MAX_READ_BYTES:
        raise ActionError("That file is too big for me to read.")
    text = path.read_text(encoding="utf-8", errors="replace")
    return {
        "name": path.name,
        "content": text[:MAX_READ_CHARS],
        "truncated": len(text) > MAX_READ_CHARS,
        "characters": len(text),
    }


# ---------- moving and renaming ----------
def _plan_move(args):
    src = _file_arg(args)
    text = str(args.get("destination") or "").replace("\\", "/").strip(" /")
    if not text:
        raise ActionError("Where should I move it?")
    first, _, rest = text.partition("/")
    folders = dt._folders()
    key = _folder_key(first, folders)
    if key is None:
        raise ActionError(
            f"I can only move files into {', '.join(sorted(folders))}. "
            "For a subfolder, say something like documents slash college."
        )
    parts = [p.strip() for p in rest.split("/") if p.strip()]
    for part in parts:
        if part in (".", "..") or re.search(r'[<>:"|?*]', part) or part.upper() in RESERVED or part.endswith("."):
            raise ActionError("That folder name isn't allowed.")
    target_dir = _inside(folders[key].joinpath(*parts))
    if target_dir == src.parent:
        raise ActionError("That file is already in that folder.")
    dest = target_dir / src.name
    counter = 1
    while dest.exists():  # never overwrite anything
        dest = target_dir / f"{src.stem} ({counter}){src.suffix}"
        counter += 1
    return src, target_dir, dest


def move_file(args):
    src, target_dir, dest = _plan_move(args)
    target_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    return {"moved": src.name, "now_called": dest.name, "into": target_dir.name}


def _plan_rename(args):
    src = _file_arg(args)
    new = str(args.get("new_name") or "").strip()
    if not new or new in (".", "..") or re.search(r'[<>:"/\\|?*]', new) or new.endswith((" ", ".")):
        raise ActionError("That isn't a valid file name.")
    if not Path(new).suffix and src.suffix:
        new += src.suffix  # keep the file type unless a new one was given
    if Path(new).stem.upper() in RESERVED:
        raise ActionError("Windows doesn't allow that file name.")
    dest = src.with_name(new)
    if dest == src:
        raise ActionError("It already has that name.")
    if dest.exists():
        raise ActionError("A file with that name already exists there.")
    return src, dest


def rename_file(args):
    src, dest = _plan_rename(args)
    src.rename(dest)
    return {"renamed": src.name, "to": dest.name}


def confirmation(action: str, args: dict):
    """The question to ask out loud before a change, or None if no question is needed."""
    try:
        if action == "move_file":
            src, target_dir, _ = _plan_move(args)
            return f"Do you want me to move {src.name} into {target_dir.name}? Say yes to confirm."
        if action == "rename_file":
            src, dest = _plan_rename(args)
            return f"Do you want me to rename {src.name} to {dest.name}? Say yes to confirm."
    except ActionError:
        return None  # execute() will explain the problem, so there is nothing to confirm
    return None


ACTIONS = {
    "find_files": find_files,
    "read_file": read_file,
    "move_file": move_file,
    "rename_file": rename_file,
}