"""
main.py - run JARVIS in the terminal.

    python main.py          -> text mode
    python main.py --voice  -> voice mode (say "Jarvis, ...")
"""
import asyncio
import sys

from brain import JarvisBrain


def describe(p: dict) -> str:
    return f"{p['tool']} {p['args']}" if p["args"] else p["tool"]


def _print_events(events: list[dict]):
    for ev in events:
        status = "ok" if ev["ok"] else "failed"
        print(f"   [tool:{ev.get('risk', '?')}] {ev['tool']} {ev['args']} -> {status}")


async def text_mode(brain: JarvisBrain):
    print("JARVIS ready. Type a command, or 'exit' to quit.\n")
    while True:
        cmd = (await asyncio.to_thread(input, "You: ")).strip()
        if cmd.lower() in {"exit", "quit"}:
            break
        if not cmd:
            continue
        try:
            reply = await brain.ask(cmd)
            while reply.pending:
                _print_events(reply.events)
                ans = await asyncio.to_thread(
                    input,
                    f"JARVIS wants to run [{describe(reply.pending)}]. Approve? (y/n): ",
                )
                reply = await brain.resolve(ans.strip().lower() in {"y", "yes"})
            _print_events(reply.events)
            print(f"JARVIS: {reply.text}\n")
        except Exception as e:  # noqa: BLE001
            print(f"Error: {e}\n")


async def voice_mode(brain: JarvisBrain):
    from voice import Voice

    try:
        v = Voice("jarvis")
    except RuntimeError as e:
        print(e)
        return

    say = lambda t: asyncio.to_thread(v.speak, t)
    print("Voice mode on. Say 'Jarvis ...'. Press Ctrl+C to stop.")
    await say("Jarvis online.")
    while True:
        try:
            heard = await asyncio.to_thread(v.listen_once)
        except RuntimeError as e:
            print(e)
            await say("I can't reach the speech service.")
            continue
        if not heard:
            continue
        print(f"Heard: {heard}")
        cmd = v.command_after_wake_word(heard)
        if cmd is None:
            continue
        if not cmd:
            await say("Yes?")
            try:
                cmd = await asyncio.to_thread(v.listen_once) or ""
            except RuntimeError as e:
                print(e)
                await say("I can't reach the speech service.")
                continue
            if not cmd:
                continue
        try:
            reply = await brain.ask(cmd)
            while reply.pending:
                await say(f"Shall I run {reply.pending['tool'].replace('_', ' ')}? Say yes or no.")
                try:
                    ans = (await asyncio.to_thread(v.listen_once) or "").lower()
                except RuntimeError:
                    ans = ""
                approved = any(w in ans for w in ("yes", "yeah", "confirm", "okay", "go ahead"))
                reply = await brain.resolve(approved)
            _print_events(reply.events)
            print(f"JARVIS: {reply.text}")
            await say(reply.text)
        except Exception as e:  # noqa: BLE001
            print(f"Error: {e}")
            await say("Sorry, something went wrong.")


async def main():
    brain = JarvisBrain()
    await brain.connect()
    try:
        await (voice_mode(brain) if "--voice" in sys.argv else text_mode(brain))
    finally:
        await brain.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nJARVIS offline.")
