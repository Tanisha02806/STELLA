import importlib
import os
import sys
import tempfile

sys.path.insert(0, "core")
os.environ["STELLA_MEMORY_DIR"] = tempfile.mkdtemp()  # a throwaway folder

import tools_notes as t


def check(name, ok):
    print(("PASS  " if ok else "FAIL  ") + name)


# notes
r = t.add_note("The router password is on the sticker under the router")
check("add a note", bool(r.get("saved")))
check("find it again", t.search_notes("router password")["count"] == 1)
check("no false match", t.search_notes("dentist")["count"] == 0)

# lists
r = t.add_todo(["milk", "eggs", "bread"], "shopping list")
check("add three shopping items", r["added"] == ["milk", "eggs", "bread"] and r["list"] == "shopping")
r = t.add_todo(["milk"], "my groceries")
check("'groceries' is the shopping list, and duplicates are skipped",
      r["list"] == "shopping" and r["already_on_the_list"] == ["milk"])
r = t.add_todo(["call mom"], "to-do list for today")
check("'to-do list for today' is the to-do list", r["list"] == "to-do")
r = t.add_todo("submit report", "my todo list")
check("a single string works", r["list"] == "to-do" and r["added"] == ["submit report"])

r = t.show_todos("my shopping list")
check("show the shopping list", r["lists"] == {"shopping": {"open": ["milk", "eggs", "bread"]}})
r = t.show_todos("the to-do list for today")
check("show the to-do list by a long spoken name",
      r["lists"].get("to-do", {}).get("open") == ["call mom", "submit report"])
r = t.show_todos("party list")
check("an unknown list shows everything with a note", r["total_open"] == 5 and "note" in r)

t = importlib.reload(t)  # re-reads the files, like a server restart
check("everything survives a restart", t.show_todos()["total_open"] == 5 and t.search_notes()["count"] == 1)

check("complete by exact name", t.complete_todo("eggs").get("completed") == "eggs")
check("complete by partial name", t.complete_todo("mom", "to-do list for today").get("completed") == "call mom")
r = t.complete_todo("zzzz")
check("no match gives an error and the open items", "error" in r and bool(r["open_items"]))
t.add_todo(["water plants", "water bill"])
r = t.complete_todo("water")
check("ambiguity is reported and nothing changes", len(r.get("matches", [])) == 2)
check("an unknown list name still finds the item",
      t.complete_todo("report", "party list").get("completed") == "submit report")
check("remove an item", t.remove_todo("bread", "shopping").get("removed") == "bread")
check("clear completed items", t.clear_completed_todos().get("removed_count") == 3)
check("delete a note", bool(t.delete_note("router").get("deleted")))
check("no notes left", t.search_notes()["count"] == 0)g
