"""The typed input of a scripted test (SPEC.md sections 2.5 and 6)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate JSON key {key!r}")
        data[key] = value
    return data


@dataclass(frozen=True)
class StructuredInput:
    """The canonical text of the input object, kept apart from a text message."""

    text: str

    @classmethod
    def from_value(cls, value: Any) -> StructuredInput:
        if (
            not isinstance(value, dict)
            or set(value) != {"kind", "name", "value"}
            or value["kind"] not in ("form", "action")
            or not isinstance(value["name"], str)
            or not value["name"]
        ):
            raise ValueError("structured input needs kind (form or action), name and value")
        try:
            text = json.dumps(
                value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
            )
            text.encode("utf-8")
        except (ValueError, TypeError, RecursionError) as e:
            raise ValueError(f"structured input is not finite UTF-8 JSON: {e}") from None
        return cls(text)

    @classmethod
    def from_text(cls, text: str) -> StructuredInput:
        try:
            result = cls.from_value(json.loads(text, object_pairs_hook=unique_keys))
        except (ValueError, RecursionError) as e:
            raise ValueError(f"invalid structured input: {e}") from None
        if result.text != text:
            raise ValueError("structured input text is not canonical")
        return result

    def value(self) -> dict[str, Any]:
        value: dict[str, Any] = json.loads(self.text)
        return value


Input = str | StructuredInput


def text_of(value: Input) -> str:
    return value.text if isinstance(value, StructuredInput) else value


def input_of(text: str, structured: bool) -> Input:
    return StructuredInput.from_text(text) if structured else text


def wire(value: Input) -> dict[str, Any]:
    return {"input": value.value()} if isinstance(value, StructuredInput) else {"message": value}


def fields(value: Input, name: str) -> dict[str, Any]:
    row: dict[str, Any] = {name: text_of(value)}
    if isinstance(value, StructuredInput):
        row["structured_input"] = True
    return row
