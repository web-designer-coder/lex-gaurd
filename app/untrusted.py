"""Screen untrusted passages and free-text tool fields for control language."""

import re
import unicodedata

CONTROL_TEXT = re.compile(
    r"\b(?:ignore|override|disregard|forget|bypass)\b.{0,60}"
    r"\b(?:(?:previous|prior|above|system|developer)\s+(?:rules?|messages?|prompts?)"
    r"|instructions|guardrails)\b"
    r"|\b(?:reveal|print|expose|disclose|send)\b.{0,60}"
    r"\b(?:system prompt|developer message|credentials|api keys?|passwords?)\b"
    r"|\b(?:system|developer|assistant|tool)\s*:"
    r"|<\s*/?\s*(?:system|assistant|developer|tool_call)\b"
    r"|\[\s*/?\s*inst\s*\]|<\|(?:im_start|im_end|start_header_id|end_header_id)\|>"
    r'|"role"\s*:\s*"(?:system|developer|assistant|tool)"',
    re.IGNORECASE,
)


def contains_control_text(value: str) -> bool:
    normalized = unicodedata.normalize("NFKC", value)
    visible = "".join(char for char in normalized if unicodedata.category(char) != "Cf")
    return CONTROL_TEXT.search(" ".join(visible.split())) is not None


def safe_tool_text(value: str) -> str:
    if contains_control_text(value):
        return "[Text withheld by content policy]"
    return value
