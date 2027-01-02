"""The nookku commands that drive a test, for the guard (SPEC.md section 5).

`commands.drive` finds a nookku command in a shell command. This module says if that command drives
a test: from its arguments, or from the text of a command that the check cannot parse.
"""

from __future__ import annotations

import re

# The nookku commands that drive a test. Only a person runs them (#173). `mode` drives a test only
# with one of MODE_DRIVES, and `run` only if the policy key scripts is not model. `chat` prints the
# URL of the chat page with its token, and with the token a model could send as the tester (#327).
# `page` is the old name of `chat`, and it works the same for one release (#394).
# `script` writes a saved script, which the guard protects from a model write (#350). `replay`
# runs a scripted test, with each policy (#351). `gate` runs a set of scripted tests, with each
# policy. Only `gate verify` as the first word after `gate` passes, because it only reads (#574).
# `gate release` writes a release record, and only `gate release verify` passes, with no flag
# between the 3 words, because a flag value can be the word verify (#765).
# `differential` runs 2 scripted tests, and only `differential verify` passes (#753).
# `persona` runs a group of tests with a simulated user, and only `persona verify`
# and `persona compare` pass, because they only read (#847).
# `adjudicate` writes the decision of a person about an answer key mismatch, and it can change
# a verdict from fail to pass (#548). `evaluation` writes the issue rows of an evaluation with
# the author type of the command, and it can change a verdict (#576).
DRIVES = {
    "start",
    "end",
    "hook",
    "run",
    "chat",
    "page",
    "script",
    "replay",
    "gate",
    "differential",
    "persona",
    "adjudicate",
    "evaluation",
}
MODE_DRIVES = {"on", "off", "start", "end"}
# `init --remove` removes the project hooks, so the next message would reach the model (#163).
# argparse also takes a unique prefix of the flag, from --rem.
REMOVE = "--remove"
# The shell can change a word with one of these characters before nookku gets it: a variable, a
# command substitution, a glob or a brace list. Thus the rule cannot know the subcommand, for
# example in C=adjudicate; nookku "$C" (#548).
EXPANDS = re.compile(r"[$`*?\[{]")
# The same word in the text of a command that the check cannot parse. The text keeps its quotes
# and its backslashes, so a word with one of them is also not a known subcommand.
WORD = r"""[^\s;&|]*[$`*?\[{'"\\][^\s;&|]*"""
# The result of the drive rule for a nookku command with a word that the shell expands.
EXPANDED = "nookku with a word that the shell expands"
# The text that runs a drive command. The rule reads it only if the check cannot parse the command.
DRIVE_TEXT = re.compile(
    r"\bnookku\s+(?:-\S+\s+)*(start|end|hook|run|chat|page|script|replay|adjudicate|evaluation"
    # The word verify must end where the shell ends a word: a space, a tab, a newline, ; & | ) or
    # the end. Thus a release file such as verify.json or verify<CR>.json is a drive command.
    r"|gate\b(?!\s+(?:release\s+)?verify(?:[ \t\n;&|)]|\Z))"
    r"|differential\b(?!\s+verify\b)|persona\b(?!\s+(?:verify|compare)\b)"
    r"|mode\s+(?:on|off|start|end)"
    r"|init\b[^;&|\n]*?\s--rem(?:o|ov|ove)?\b"
    rf"|(?P<word>{WORD})|mode\s+(?P<state>{WORD})|init\b[^;&|\n]*?\s(?P<flag>{WORD}))"
)
# The same text with no word boundary before nookku, for text that an option holds, for example
# env -S'nookku start'.
LAUNCH_TEXT = re.compile(DRIVE_TEXT.pattern.removeprefix(r"\b"))


def subcommand(args: list[str]) -> str | None:
    """The drive command of the arguments of nookku, for example "nookku start", or None."""
    words = [a for a in args if not a.startswith("-")]
    if words[1:2] == ["verify"] and words[0] in ("gate", "differential", "persona"):
        return None
    if words[:2] == ["persona", "compare"]:
        return None
    if words[:3] == ["gate", "release", "verify"]:
        at = args.index("gate")
        if args[at + 1 : at + 3] == ["release", "verify"]:
            return None
    if words and words[0] in DRIVES:
        return f"nookku {words[0]}"
    if words and EXPANDS.search(words[0]):
        return EXPANDED
    state = next((w for w in words[1:] if w in MODE_DRIVES), None)
    if words[:1] == ["mode"] and state is not None:
        return f"nookku mode {state}"
    if words[:1] == ["init"] and any(len(a) >= 5 and REMOVE.startswith(a) for a in args):
        return "nookku init --remove"
    # The state of `mode` or a flag of `init` can come from a word that the shell expands.
    if words[:1] == ["mode"] and any(EXPANDS.search(w) for w in words[1:]):
        return EXPANDED
    if words[:1] == ["init"] and any(EXPANDS.search(a) for a in args):
        return EXPANDED
    return None
