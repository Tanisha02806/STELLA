import sys

sys.path.insert(0, "clients")

import devicetools as d

profiles = d._chrome_profiles()
if not profiles:
    print("No Chrome profiles found. Is Chrome installed and signed in on this PC?")
else:
    print("Your Chrome profiles:")
    for folder, info in profiles.items():
        print(f"  {folder:<12} name: {info.get('name')!s:<20} email: {info.get('user_name') or '(not signed in)'}")

if len(sys.argv) > 1:
    wanted = " ".join(sys.argv[1:])
    print(f"\nOpening '{wanted}':", d.execute("open_chrome_profile", {"name": wanted}))
else:
    print("\nTo try one, run: python test_profiles.py marwadi")