"""Tools for the folders, files and Chrome profiles on the device Stella is being spoken to on."""
import runtime
from tool_registry import tool


@tool(
    description=(
        "Open a folder in File Explorer on the computer, such as Pictures, Documents, Downloads, "
        "Desktop, Music or Videos. Only use this when the user clearly asks to open a folder."
    ),
    params={"name": {"type": "string", "description": "The folder's everyday name, such as 'pictures' or 'downloads'."}},
)
def open_folder(name: str) -> dict:
    return runtime.device_call("open_folder", {"name": name})


@tool(
    description=(
        "Open Chrome signed in to one of the user's own Google accounts, using the matching Chrome "
        "profile, such as their personal, college or friends account. Use this for requests like "
        "'open my college account' or 'open my personal Google account', not open_website. "
        "Optionally open a website inside that account."
    ),
    params={
        "name": {
            "type": "string",
            "description": "Which account, as the user said it, such as 'college', 'marwadi' or 'personal'.",
        },
        "url": {
            "type": "string",
            "description": "Optional web address to open in that account, such as 'mail.google.com'. Leave empty to just open the profile.",
        },
    },
    required=["name"],
)
def open_chrome_profile(name: str, url: str = "") -> dict:
    return runtime.device_call("open_chrome_profile", {"name": name, "url": url})