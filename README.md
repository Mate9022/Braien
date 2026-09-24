# Braien

Braien is a personal assistant project built in Python. This first milestone is a small text-based prototype with a deliberately modular structure; voice, memory, and integrations can be added behind stable interfaces later.

## Requirements

- Python 3.13 or newer

## Run

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
braien
```

Type `help` to see available commands and `exit` to quit.

## Initial architecture

- `core`: request/response contracts and the application loop
- `brain`: command understanding and response selection
- `tools`: explicitly registered actions Braien is allowed to perform

The first version has no external dependencies and does not execute arbitrary shell commands.
