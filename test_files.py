import shutil
import sys

sys.path.insert(0, "clients")

import devicetools as d  # noqa: E402  (import this first)
import devicefiles  # noqa: E402,F401


def check(name, ok):
    print(("PASS  " if ok else "FAIL  ") + name)


folders = d._folders()
key = "documents" if "documents" in folders else next(iter(folders))
base = folders[key]
note = base / "stella_test_note.txt"
private = base / "stella_test_password.txt"
sub = base / "Stella test folder"
print(f"Testing inside your {key} folder. Everything it creates is removed at the end.\n")

note.write_text("hello from the stella file test", encoding="utf-8")
private.write_text("not really a secret", encoding="utf-8")
try:
    r = d.execute("find_files", {"query": "stella test note"})
    check("find the test file", r.get("found", 0) >= 1 and r["files"][0]["name"] == "stella_test_note.txt")
    path = r["files"][0]["path"]

    r = d.execute("read_file", {"path": path})
    check("read it", r.get("content") == "hello from the stella file test")

    ask = d.confirmation("rename_file", {"path": path, "new_name": "stella_test_renamed"})
    print("      she would ask:", ask)
    check("rename asks first", bool(ask))
    r = d.execute("rename_file", {"path": path, "new_name": "stella_test_renamed"})
    check("rename keeps the .txt", r.get("to") == "stella_test_renamed.txt")

    new_path = str(base / "stella_test_renamed.txt")
    args = {"path": new_path, "destination": f"{key}/Stella test folder"}
    ask = d.confirmation("move_file", args)
    print("      she would ask:", ask)
    check("move asks first", bool(ask))
    d.execute("move_file", args)
    check("move into a new subfolder", (sub / "stella_test_renamed.txt").exists())

    check("a file outside the folders is refused", "error" in d.execute("read_file", {"path": r"C:\Windows\win.ini"}))
    check("'..' tricks are refused", "error" in d.execute("read_file", {"path": str(base / ".." / ".." / "Windows" / "win.ini")}))
    check("private-looking names are refused", "error" in d.execute("read_file", {"path": str(private)}))
    check("Stella's own files are refused", "error" in d.execute("read_file", {"path": str(d.ROOT / ".env")}))
    check("there is no delete", "error" in d.execute("delete_file", {"path": new_path}))
    check("a bad move asks nothing", d.confirmation("move_file", {"path": new_path, "destination": "c:/windows"}) is None)
finally:
    note.unlink(missing_ok=True)
    private.unlink(missing_ok=True)
    (base / "stella_test_renamed.txt").unlink(missing_ok=True)
    shutil.rmtree(sub, ignore_errors=True)