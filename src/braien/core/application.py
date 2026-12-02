"""Application coordinator between the brain and its allowed tools."""

from braien.core.contracts import AssistantResponse, Brain
from braien.core.tools import ToolRegistry


class Assistant:
    def __init__(self, brain: Brain, tools: ToolRegistry | None = None) -> None:
        self._brain = brain
        self._tools = tools or ToolRegistry()

    def respond(self, message: str) -> AssistantResponse:
        result = self._brain.respond(message)
        if isinstance(result, AssistantResponse):
            return result

        return AssistantResponse(self._tools.execute(result.name, result.arguments))

    def clear_history(self) -> None:
        self._brain.clear_history()
