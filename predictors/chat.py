"""The team's group chat: one shared conversation per round that every agent posts to and the
model agents read.

Each council round opens a room (the round's run_id). Cameron and Dillon post their findings, Clayton
his numbers, Taylor the proposal, Patrick and Matthew their cases, the debate, the votes and Taylor's
decision; when the round settles, the outcome and everyone's review land in the same room.

Every message goes to Agent Towers as a "chat" event, so Nate and Drew can watch the conversation live
in the page's Group chat tab. The paid agents (Patrick, Matthew) read the room's transcript in their
debate turns and ballots, so they answer what the others actually said.

Posting costs nothing: messages are written from what each agent already produced. The transcript
handed to a model is capped (MAX_PROMPT_CHARS) so reading the chat can't blow up a prompt.
"""
from .ledger import utc_now

MAX_TEXT = 1200          # one message
MAX_PROMPT_CHARS = 6000  # the most chat text handed to a model in one prompt (newest kept)


class GroupChat:
    def __init__(self, room, symbol=None, emit=lambda event: None, messages=None, title=None):
        self.room, self.symbol, self.emit, self.title = room, symbol, emit, title
        self.messages = list(messages or [])

    def post(self, agent, text, to=None, kind="say"):
        text = " ".join(str(text).split())[:MAX_TEXT]
        if not text:
            return None
        msg = {"seq": len(self.messages) + 1, "agent": agent, "to": list(to or []), "kind": kind, "text": text,
               "at": utc_now()}
        self.messages.append(msg)
        ev = {"type": "chat", "agent": agent, "id": f"{self.room}-chat-{msg['seq']}", "room": self.room,
              "symbol": self.symbol, "kind": kind, "text": text, "to": msg["to"]}
        if self.title:
            ev["title"] = self.title
        self.emit(ev)
        return msg

    def transcript(self, limit=MAX_PROMPT_CHARS):
        """The conversation as plain lines for a prompt, newest kept when it is too long."""
        lines = []
        for m in self.messages:
            to = f" → {', '.join(m['to'])}" if m["to"] else ""
            lines.append(f"{m['agent']}{to}: {m['text']}")
        out, size = [], 0
        for line in reversed(lines):
            if size + len(line) + 1 > limit:
                out.append("(earlier messages cut)")
                break
            out.append(line)
            size += len(line) + 1
        return "\n".join(reversed(out))
