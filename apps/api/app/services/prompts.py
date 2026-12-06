"""Prompt templates live in app/prompts/*.md with {{PLACEHOLDER}} variables."""

import re
from functools import cache
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
_PLACEHOLDER_RE = re.compile(r"\{\{([A-Z_]+)\}\}")


@cache
def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def render(template: str, **values: str) -> str:
    """Fills every {{KEY}}; fails loudly on a missing or unused value."""
    names = set(_PLACEHOLDER_RE.findall(template))
    missing = names - values.keys()
    unused = values.keys() - names
    if missing or unused:
        raise KeyError(f"prompt placeholders missing={sorted(missing)} unused={sorted(unused)}")
    return _PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], template)


def render_prompt(name: str, **values: str) -> str:
    return render(load_prompt(name), **values)
