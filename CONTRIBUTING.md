# Contributing to py-memory-guard

Thank you for your interest in contributing!

## Development Setup

```bash
git clone https://github.com/litvinleonid-alt/py-memory-guard.git
cd py-memory-guard
pip install -e ".[dev]"
pytest
```

## Guidelines

- Keep runtime dependencies minimal (`psutil` only for the core package).
- Add unit tests for every bug fix or new safety pattern.
- Ensure `python -m compileall src tests` and `pytest` pass cleanly on Python 3.10+.
- Write clear commit messages and keep pull requests focused on a single topic.
