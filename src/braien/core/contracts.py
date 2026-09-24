"""Shared contracts for Braien components."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class AssistantResponse:
    text: str


class Brain(Protocol):
    def respond(self, message: str) -> AssistantResponse: ...
