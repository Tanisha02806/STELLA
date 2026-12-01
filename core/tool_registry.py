"""Stella's tool framework: describe a function once and the model can call it."""
import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

log = logging.getLogger("stella.tools")

REGISTRY = {}  # name -> {"fn": function, "declaration": dict}

TOOL_TIMEOUT = 30  # seconds before a stuck tool is given up on
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="stella-tool")


def tool(description: str, params: dict = None, required: list = None):
    """Decorator that registers a function as a tool Stella can use.

    params describes each input, for example:
        {"city": {"type": "string", "description": "The city name"}}
    By default every listed param is required.
    """

    def register(fn):
        declaration = {"name": fn.__name__, "description": description}
        if params:
            declaration["parameters"] = {
                "type": "object",
                "properties": params,
                "required": list(params) if required is None else required,
            }
        REGISTRY[fn.__name__] = {"fn": fn, "declaration": declaration}
        return fn

    return register


def declarations() -> list:
    return [t["declaration"] for t in REGISTRY.values()]


def names() -> list:
    return list(REGISTRY)


def run(name: str, args: dict) -> dict:
    """Run a tool. Always returns a dict, even when something goes wrong or hangs."""
    entry = REGISTRY.get(name)
    if entry is None:
        log.warning("Model asked for an unknown tool: %s", name)
        return {"error": f"There is no tool called '{name}'."}

    log.info("Calling tool %s(%s)", name, args)
    future = _POOL.submit(entry["fn"], **(args or {}))
    try:
        result = future.result(timeout=TOOL_TIMEOUT)
    except FutureTimeout:
        log.error("Tool %s did not finish within %ss", name, TOOL_TIMEOUT)
        return {"error": f"{name} took too long and was given up on. Tell the user it timed out."}
    except TypeError as e:
        log.warning("Bad arguments for %s: %s", name, e)
        return {"error": f"Bad arguments for {name}: {e}"}
    except Exception as e:
        log.exception("Tool %s failed", name)
        return {"error": f"{name} failed: {type(e).__name__}: {e}"}

    if not isinstance(result, dict):
        result = {"result": result}
    log.info("Tool %s -> %s", name, str(result)[:200])
    return result