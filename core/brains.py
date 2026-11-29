import os


class GeminiBrain:
    MAX_TOOL_STEPS = 5

    def __init__(self, system_prompt: str, tools=None):
        from google import genai
        from google.genai import types

        self.types = types
        self.client = genai.Client(
            api_key=os.getenv("GEMINI_API_KEY"),
            http_options=types.HttpOptions(
                timeout=60000,  # 60 seconds, then raise an error instead of freezing
                retry_options=types.HttpRetryOptions(attempts=2),
            ),
        )
        self.model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        self.system_prompt = system_prompt
        self.tools = tools  # anything with declarations() and run(name, args)

    def _config(self, extra_system: str):
        t = self.types
        system = self.system_prompt
        if extra_system:
            system += "\n\n" + extra_system
        cfg = dict(system_instruction=system)

        level = os.getenv("GEMINI_THINKING", "").strip()
        if level:
            cfg["thinking_config"] = t.ThinkingConfig(thinking_level=level)

        if self.tools and self.tools.declarations():
            cfg["tools"] = [t.Tool(function_declarations=self.tools.declarations())]
            # We run the tool loop ourselves, so we can control and log it
            cfg["automatic_function_calling"] = t.AutomaticFunctionCallingConfig(disable=True)
        return t.GenerateContentConfig(**cfg)

    def stream(self, history, extra_system: str = ""):
        """Yield reply text chunk by chunk, running tools along the way."""
        t = self.types
        contents = [
            t.Content(
                role="model" if m["role"] == "assistant" else "user",
                parts=[t.Part(text=m["content"])],
            )
            for m in history
        ]
        config = self._config(extra_system)

        need_space = False  # keep words apart across a tool call
        last_char = ""

        for _ in range(self.MAX_TOOL_STEPS + 1):
            parts, calls = [], []
            for chunk in self.client.models.generate_content_stream(
                model=self.model, contents=contents, config=config
            ):
                if not chunk.candidates:
                    continue
                content = chunk.candidates[0].content
                if content is None or not content.parts:
                    continue
                for part in content.parts:
                    parts.append(part)  # keep EVERY part: thought signatures live here
                    if part.function_call:
                        calls.append(part.function_call)
                    elif part.text and not part.thought:
                        if need_space and last_char and not last_char.isspace():
                            yield " "
                        need_space = False
                        last_char = part.text[-1]
                        yield part.text

            if not calls:
                return

            # The model wants tools: run them, then let it continue
            contents.append(t.Content(role="model", parts=parts))
            results = []
            for fc in calls:
                result = self.tools.run(fc.name, dict(fc.args or {}))
                results.append(t.Part.from_function_response(name=fc.name, response=result))
            contents.append(t.Content(role="user", parts=results))
            need_space = True

        yield " Sorry, I got tangled up using my tools there."


class ClaudeBrain:
    """Text only for now: tools are not wired up for Claude yet."""

    def __init__(self, system_prompt: str, tools=None):
        import anthropic

        self.client = anthropic.Anthropic()
        self.model = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
        self.system_prompt = system_prompt

    def stream(self, history, extra_system: str = ""):
        system = self.system_prompt
        if extra_system:
            system += "\n\n" + extra_system
        with self.client.messages.stream(
            model=self.model,
            max_tokens=1024,
            system=system,
            messages=history,
        ) as stream:
            for text in stream.text_stream:
                yield text


def make_brain(system_prompt: str, tools=None):
    choice = os.getenv("BRAIN", "gemini").lower()
    if choice == "gemini":
        return GeminiBrain(system_prompt, tools)
    if choice == "claude":
        return ClaudeBrain(system_prompt, tools)
    raise ValueError(f"Unknown BRAIN '{choice}'. Use 'gemini' or 'claude'.")