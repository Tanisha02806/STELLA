import sys
import time

sys.path.insert(0, "clients")

import devicetools as d

print("1. dim by 20 percent:", d.execute("change_brightness", {"direction": "down", "amount": 20}))
time.sleep(2)
print("2. back up by 20 percent:", d.execute("change_brightness", {"direction": "up", "amount": 20}))
time.sleep(1)
print("3. set to 70 percent:", d.execute("set_brightness", {"percent": 70}))
print("4. bad direction:", d.execute("change_brightness", {"direction": "sideways"}))
print("Your screen should have dipped and come back. Set it how you like it again if needed.")