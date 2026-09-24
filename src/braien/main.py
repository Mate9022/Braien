"""Command-line entry point."""

from braien.brain.simple import SimpleBrain


def main() -> None:
    brain = SimpleBrain()
    print("Braien elindult. Írd be: help. Kilépés: exit.")
    while True:
        try:
            message = input("Te> ")
        except (EOFError, KeyboardInterrupt):
            print("\nBraien> Viszlát!")
            break
        if message.strip().casefold() in {"exit", "quit", "kilépés"}:
            print("Braien> Viszlát!")
            break
        print(f"Braien> {brain.respond(message).text}")


if __name__ == "__main__":
    main()
