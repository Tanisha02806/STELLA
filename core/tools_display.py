"""Tools for the screen of the device Stella is being spoken to on."""
import runtime
from tool_registry import tool


@tool(
    description=(
        "Set the screen brightness of the computer the user is talking on, from 5 to 100 percent. "
        "Only works on laptop screens."
    ),
    params={"percent": {"type": "integer", "description": "The brightness, from 5 to 100."}},
)
def set_brightness(percent: int) -> dict:
    return runtime.device_call("set_brightness", {"percent": percent})


@tool(
    description="Make the screen brighter or dimmer by a little, for 'brighter' or 'dim the screen'.",
    params={
        "direction": {"type": "string", "enum": ["up", "down"], "description": "Brighter or dimmer."},
        "amount": {
            "type": "integer",
            "description": "How many percent to change it by. Use 10 for 'a bit' and 25 for 'a lot'.",
        },
    },
    required=["direction"],
)
def change_brightness(direction: str, amount: int = 10) -> dict:
    return runtime.device_call("change_brightness", {"direction": direction, "amount": amount})