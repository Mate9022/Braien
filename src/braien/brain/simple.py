"""A starter rule-based brain, replaceable behind the Brain contract."""

from datetime import datetime

from braien.core.contracts import AssistantResponse


class SimpleBrain:
    def respond(self, message: str) -> AssistantResponse:
        command = message.strip().casefold()
        if command in {"help", "segítség", "súgó"}:
            return AssistantResponse("Parancsok: help (súgó), idő (pontos idő), exit (kilépés).")
        if command in {"idő", "mennyi az idő", "hány óra van"}:
            now = datetime.now().astimezone().strftime("%H:%M")
            return AssistantResponse(f"Most {now} van.")
        if not command:
            return AssistantResponse("Nem hallottam parancsot.")
        return AssistantResponse(f"Ezt még nem tudom: {message.strip()}")
