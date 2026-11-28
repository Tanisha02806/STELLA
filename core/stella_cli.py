from dotenv import load_dotenv
import traceback

load_dotenv(override=True)

from brains import make_brain
from personality import SYSTEM_PROMPT

brain = make_brain(SYSTEM_PROMPT)
history = []  # neutral format: {"role": "user"/"assistant", "content": "..."}


def chat(user_text: str) -> str:
    history.append({"role": "user", "content": user_text})
    reply = ""
    try:
        for piece in brain.stream(history):
            print(piece, end="", flush=True)
            reply += piece
    except Exception as e:
        history.pop()  # keep history valid after a failure
        traceback.print_exc()
        print(f"\n[Error: {e}]")
        return ""
    if not reply:
        history.pop()
        print("[No reply received]")
        return ""
    history.append({"role": "assistant", "content": reply})
    return reply


def main():
    print("Stella is online. Type 'exit' to quit.\n")
    while True:
        user_input = input("You: ").strip()
        if not user_input:
            continue
        if user_input.lower() in ("exit", "quit"):
            print("Stella: Goodbye. I'll be here when you need me.")
            break
        print("Stella: ", end="", flush=True)
        chat(user_input)
        print("\n")


if __name__ == "__main__":
    main()