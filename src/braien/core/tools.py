"""Explicit allowlist of actions available to the assistant."""

from collections.abc import Iterable, Mapping

from braien.core.contracts import Tool


class ToolRegistry:
    def __init__(self, tools: Iterable[Tool] = ()) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if not tool.name.strip():
            raise ValueError("A tool must have a non-empty name.")
        if tool.name in self._tools:
            raise ValueError(f"A tool named {tool.name!r} is already registered.")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    @property
    def schemas(self) -> list[dict[str, object]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": dict(tool.parameters),
                },
            }
            for tool in self._tools.values()
        ]

    def requires_confirmation(self, name: str) -> bool:
        """True for destructive tools that the chat model may only propose, not run."""
        return bool(getattr(self.get(name), "requires_confirmation", False))

    def confirmation_question(self, name: str, arguments: Mapping[str, object]) -> str:
        tool = self.get(name)
        ask = getattr(tool, "confirmation_question", None)
        if callable(ask):
            try:
                return str(ask(arguments))
            except (KeyError, OSError, TypeError, ValueError):
                pass
        return f"Biztosan végrehajtsam ezt: {name}? (igen/nem)"

    def execute(self, name: str, arguments: Mapping[str, object]) -> str:
        tool = self.get(name)
        if tool is None:
            return "Ez a művelet nincs engedélyezve."
        try:
            return tool.execute(arguments)
        except (ArithmeticError, KeyError, OSError, TypeError, ValueError) as error:
            return f"Nem sikerült végrehajtani: {error}"
