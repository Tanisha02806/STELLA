"""Stella's tool framework: describe a function once and the model can call it."""
import logging

log = logging.getLogger("stella.tools")

REGISTRY = {}  # name -> {"fn": function, "declaration": dict}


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
    """Run a tool. Always returns a dict, even when something goes wrong."""
    entry = REGISTRY.get(name)
    if entry is None:
        log.warning("Model asked for an unknown tool: %s", name)
        return {"error": f"There is no tool called '{name}'."}
    try:
        result = entry["fn"](**(args or {}))
    except TypeError as e:
        log.warning("Bad arguments for %s: %s", name, e)
        return {"error": f"Bad arguments for {name}: {e}"}
    except Exception as e:
        log.exception("Tool %s failed", name)
        return {"error": f"{name} failed: {type(e).__name__}: {e}"}
    if not isinstance(result, dict):
        result = {"result": result}
    log.info("Tool %s(%s) -> %s", name, args, str(result)[:200])
    return result