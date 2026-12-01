import sys
import time

sys.path.insert(0, "clients")

import devicetools as d

print("1. volume down 10 percent:", d.execute("change_volume", {"direction": "down", "amount": 10}))
time.sleep(1)
print("2. volume up 10 percent (back where it was):", d.execute("change_volume", {"direction": "up", "amount": 10}))
print("3. open Notepad:", d.execute("open_app", {"name": "the notepad app"}))
print("4. unknown app:", d.execute("open_app", {"name": "photoshop"}))
print("5. bad website:", d.execute("open_website", {"url": "file:///C:/Windows"}))
print("6. unknown action:", d.execute("format_disk", {}))
print("7. shutdown asks first:", d.confirmation("power", {"action": "shutdown"}))
print("8. volume needs no question:", d.confirmation("set_volume", {"percent": 30}))