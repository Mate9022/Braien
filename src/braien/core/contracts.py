"""Shared contracts for Braien components."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol


class VoiceEmotion(StrEnum):
    """A lightweight delivery cue for speech output."""

    NEUTRAL = "neutral"
    PLAYFUL = "playful"
    LAUGH = "laugh"
    CHEERFUL = "cheerful"
    EMPATHETIC = "empathetic"
    SAD = "sad"


@dataclass(frozen=True)
class AssistantResponse:
    text: str
    emotion: VoiceEmotion = VoiceEmotion.NEUTRAL
    streamed: bool = False  # already shown (and queued for speech) while it was written


@dataclass(frozen=True)
class ToolCall:
    """A request from the brain to run one explicitly registered tool."""

    name: str
    arguments: Mapping[str, object] = field(default_factory=dict)


BrainResult = AssistantResponse | ToolCall


class Brain(Protocol):
    def respond(self, message: str) -> BrainResult: ...

    def clear_history(self) -> None: ...


class Tool(Protocol):
    name: str
    description: str
    parameters: Mapping[str, object]

    def execute(self, arguments: Mapping[str, object]) -> str: ...
