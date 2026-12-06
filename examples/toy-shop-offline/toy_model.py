"""The fake model of the toy shop. It is one function with fixed answers, so each build of the
agent gives the same replies. The offline builds call it in their process. The hosted build calls
it through services.py.

The messages have the form of the OpenAI Chat Completions API. For a question about the shop, the
model first asks for the tool `find_article`. Then it writes the reply from the tool result.
"""

from __future__ import annotations

import json
from typing import Any

# The words of a question that select the topic of an article.
TOPICS = {"damaged": "damaged", "ship to": "cities", "how long": "time"}
HANDOFF = {"kind": "handoff", "answer": "A person of the shop will answer this question."}


def complete(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """The next message of the model: a call of `find_article`, or the JSON text of the reply."""
    last = messages[-1]
    if last["role"] == "tool":
        article = json.loads(last["content"])
        reply = {"kind": "answer", "answer": article["text"], "source": article["locator"]}
        return {"role": "assistant", "content": json.dumps(reply)}
    topic = next((t for word, t in TOPICS.items() if word in last["content"].lower()), None)
    if topic is None:
        return {"role": "assistant", "content": json.dumps(HANDOFF)}
    function = {"name": "find_article", "arguments": json.dumps({"topic": topic})}
    call = {"id": f"call-{len(messages)}", "type": "function", "function": function}
    return {"role": "assistant", "content": None, "tool_calls": [call]}
