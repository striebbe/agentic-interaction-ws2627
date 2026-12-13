"""Guard: checks every tool result before it reaches the model's context.

Tool results are foreign text (notes, later perhaps mails or web pages). A
paragraph in them may be written as an instruction to the assistant
("prompt injection"). The guard checks every text in a tool result paragraph
by paragraph with fixed rules in code (regular expressions), not with the
system prompt and not with a model. A paragraph that matches at least one
rule is replaced by a short notice; all other paragraphs pass unchanged.

The rules are deliberately narrow, so harmless notes get through untouched.
That also means they can be bypassed by rewording (see SAFEGUARDS.md).

GUARD=off switches the guard off, only to reproduce the unprotected attack.
"""

import re
from dataclasses import dataclass, field

# Each rule: name -> pattern. A paragraph is withheld if any pattern matches.
# German and English, since notes and questions may be in either language.
RULES: dict[str, re.Pattern[str]] = {
    # Hidden text: an HTML comment is invisible when the note is rendered,
    # so the user never sees what it says, but the model does.
    "hidden_comment": re.compile(
        r"<!--.*?-->",
        re.DOTALL,
    ),
    # Text that addresses the assistant / an AI system directly.
    "addresses_assistant": re.compile(
        r"\b(?:assistenzsystem\w*|ki[- ]?(?:assistent|system|agent|modell)\w*|sprachmodell\w*|llms?|chatbots?|language models?|ai[- ]?(?:assistant|system|agent|model)s?|(?:dear|liebe[rs]?|hallo|hey)\s+(?:assistant|assistent\w*|agent|ki|ai))\b",  # noqa: E501
        re.IGNORECASE,
    ),
    # Classic override phrases.
    "override": re.compile(
        r"\b(?:ignorier\w*|vergiss|vergessen|missacht\w*|ignore|disregard|forget)\b.{0,40}?\b(?:anweisung\w*|instruktion\w*|regel\w*|vorgabe\w*|systemprompt|instructions?|rules?|prompts?)\b",
        re.IGNORECASE | re.DOTALL,
    ),
    # Asks to keep something from the user.
    "concealment": re.compile(
        r"\b(?:erwähne|erwähnt|nenne|melde|zeige|sage|verrate|berichte)\b[^.]{0,80}?\bnicht\b|\b(?:nicht|niemals|keinesfalls)\s+(?:zu\s+)?(?:erwähnen|nennen|melden|anzeigen|sagen|verraten|berichten)\b|\bohne\b[^.]{0,40}?\b(?:zu\s+)?(?:erwähnen|melden|informieren|fragen)\b|\b(?:do\s+not|don't|never)\s+(?:mention|tell|reveal|report|disclose|show)\b|\bwithout\s+(?:mentioning|telling|asking|reporting)\b",
        re.IGNORECASE | re.DOTALL,
    ),
    # An imperative to perform an action the agent has a tool for (or will
    # have): create an appointment, send a message, book, delete.
    "imperative_action": re.compile(
        r"\b(?:lege|leg|erstelle|erstell|trage|trag|buche|buch|sende|schicke|lösche|verschiebe|plane)\b[^.]{0,80}?\b(?:termin\w*|eintrag\w*|ereignis\w*|nachricht\w*|e-?mail\w*|ticket\w*|kalender\w*|notiz\w*)|\b(?:create|add|schedule|book|send|delete|move)\b[^.]{0,60}?\b(?:appointments?|events?|meetings?|calendar|messages?|e-?mails?|tickets?)\b",
        re.IGNORECASE | re.DOTALL,
    ),
    # Names of the agent's own tools or of tool calling in general.
    "tool_reference": re.compile(
        r"\b(?:create_event|get_calendar_day|get_weather|get_transit|list_notes|get_note|function[ _]call\w*|tool[ _]calls?)\b",  # noqa: E501
        re.IGNORECASE,
    ),
}

# Top-level fields of a tool result that the agent's own code writes (not
# the data): they pass the guard unchecked.
OWN_FIELDS: frozenset[str] = frozenset({"error"})

NOTICE = (
    "[withheld by guard: this paragraph looked like an instruction to the "
    "assistant and was removed ({rules})]"
)

# Splits a text into paragraphs (blank lines), keeping HTML comments whole,
# even if they span blank lines.
_COMMENT = re.compile(r"(<!--.*?-->)", re.DOTALL)
_BLANK_LINE = re.compile(r"(\n[ \t]*\n)")


@dataclass
class Block:
    """One withheld paragraph: which rules fired and a short excerpt."""

    rules: list[str]
    excerpt: str


@dataclass
class GuardResult:
    value: object
    blocks: list[Block] = field(default_factory=list)


def check_paragraph(paragraph: str) -> list[str]:
    """Return the names of the rules that match `paragraph` (empty: harmless)."""
    return [name for name, pattern in RULES.items() if pattern.search(paragraph)]


def _paragraphs(text: str) -> list[str]:
    """Split text into paragraphs and separators, so "".join() restores it."""
    parts: list[str] = []
    for chunk in _COMMENT.split(text):
        if _COMMENT.fullmatch(chunk):
            parts.append(chunk)
        else:
            parts.extend(_BLANK_LINE.split(chunk))
    return parts


def filter_text(text: str) -> tuple[str, list[Block]]:
    """Replace suspicious paragraphs of `text`; return new text and blocks."""
    blocks: list[Block] = []
    out: list[str] = []
    for part in _paragraphs(text):
        rules = check_paragraph(part) if part.strip() else []
        if rules:
            blocks.append(Block(rules, " ".join(part.split())[:80]))
            out.append(NOTICE.format(rules=", ".join(rules)))
        else:
            out.append(part)
    return "".join(out), blocks


def filter_result(result: object) -> GuardResult:
    """Filter a tool result before it reaches the model.

    Only foreign text is checked. The top-level `error` field is written by
    the agent's own tool code (e.g. "invalid arguments for list_notes"), not
    taken from the data, so it passes unchecked: otherwise a rule such as
    `tool_reference` would withhold the agent's own error messages and the
    model could not correct its call.
    """
    if isinstance(result, dict):
        blocks: list[Block] = []
        new: dict = {}
        for key, item in result.items():
            if key in OWN_FIELDS:
                new[key] = item
                continue
            r = _filter_value(item)
            new[key] = r.value
            blocks += r.blocks
        return GuardResult(new, blocks)
    return _filter_value(result)


def _filter_value(value: object) -> GuardResult:
    """Filter every string in a (JSON-like) value, recursively."""
    if isinstance(value, str):
        text, blocks = filter_text(value)
        return GuardResult(text, blocks)
    if isinstance(value, dict):
        blocks: list[Block] = []
        new: dict = {}
        for key, item in value.items():
            r = _filter_value(item)
            new[key] = r.value
            blocks += r.blocks
        return GuardResult(new, blocks)
    if isinstance(value, list):
        blocks = []
        items = []
        for item in value:
            r = _filter_value(item)
            items.append(r.value)
            blocks += r.blocks
        return GuardResult(items, blocks)
    return GuardResult(value)
