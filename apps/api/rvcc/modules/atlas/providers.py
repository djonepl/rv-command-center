"""Who works out what a question means.

A provider turns a question into Intents and nothing else. The answer is always written by answers.py from live
readings, so no provider, a language model included, can invent a reading or see one. The one Intent that changes
something, "stairs", comes from the rules in stairs.py. A provider added later must not be allowed to return it.

- "local": the rules in intents.py. No internet, no cost. The only one in use.
- "openai" and "ollama" are prepared for a later phase and connected to nothing. OpenAI will use the key, the model
  prices and the monthly budget that ai.py already keeps; Ollama will run a model such as Qwen on the RV's own server.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from . import ai
from .intents import Intent, understand


@dataclass(frozen=True)
class Question:
    text: str
    last: list[Intent]  # what the question before was about
    names: list[str]  # names of rooms and equipment


class NotConnected(Exception):
    pass


class Provider(Protocol):
    id: str
    label: str

    async def status(self, session: AsyncSession, settings, now: datetime) -> tuple[bool, str]: ...  # (usable, for people)
    async def understand(self, q: Question) -> list[Intent]: ...


class Local:
    id, label = "local", "Built in"

    async def status(self, session, settings, now):
        return True, "In use. Works without the internet and costs nothing."

    async def understand(self, q):
        return understand(q.text, q.last, q.names)


class _Later:
    async def understand(self, q):
        raise NotConnected(self.id)


class OpenAI(_Later):
    id, label = "openai", "OpenAI"

    async def status(self, session, settings, now):
        why = await ai.blocked(session, settings, now)
        return False, "Not used for conversations yet. " + (str(why) if why else f"Key and budget for {settings.ai_model} are ready for it.")


class Ollama(_Later):
    id, label = "ollama", "Ollama on this server"

    async def status(self, session, settings, now):
        return False, "Not installed. Prepared for a later phase."


PROVIDERS: dict[str, Provider] = {p.id: p for p in (Local(), OpenAI(), Ollama())}
