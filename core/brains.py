import os


class GeminiBrain:
    def __init__(self, system_prompt: str):
        from google import genai
        from google.genai import types

        self.types = types
        self.client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
        self.model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
        self.system_prompt = system_prompt

    def stream(self, history):
        """Yield reply text chunk by chunk."""
        t = self.types
        contents = [
            t.Content(
                role="model" if m["role"] == "assistant" else "user",
                parts=[t.Part(text=m["content"])],
            )
            for m in history
        ]
        level = os.getenv("GEMINI_THINKING", "").strip()
        if level:
            config = t.GenerateContentConfig(
                system_instruction=self.system_prompt,
                thinking_config=t.ThinkingConfig(thinking_level=level),
            )
        else:
            config = t.GenerateContentConfig(system_instruction=self.system_prompt)
        for chunk in self.client.models.generate_content_stream(
            model=self.model, contents=contents, config=config
        ):
            if chunk.text:
                yield chunk.text


class ClaudeBrain:
    def __init__(self, system_prompt: str):
        import anthropic

        self.client = anthropic.Anthropic()
        self.model = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
        self.system_prompt = system_prompt

    def stream(self, history):
        with self.client.messages.stream(
            model=self.model,
            max_tokens=1024,
            system=self.system_prompt,
            messages=history,
        ) as stream:
            for text in stream.text_stream:
                yield text


def make_brain(system_prompt: str):
    choice = os.getenv("BRAIN", "gemini").lower()
    if choice == "gemini":
        return GeminiBrain(system_prompt)
    if choice == "claude":
        return ClaudeBrain(system_prompt)
    raise ValueError(f"Unknown BRAIN '{choice}'. Use 'gemini' or 'claude'.")