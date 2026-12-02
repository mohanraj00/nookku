"""The checks of scripts/proof_setup.py that need no model (#511)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from proof_setup import (
    HELPER,
    PARTS,
    TOOLS,
    checks_run,
    example_of,
    files,
    kept_file,
    missing_parts,
    passed,
    prepare,
)

from nookku import node_helper

FULL = (
    "- **In and out:** app.py, class Shop.\n"
    "- **Model harnesses:** claude-code.\n"
    "- **Backends:** STOCK_URL.\n"
    "- **Store:** state.json.\n"
    "- **Rules and docs:** RULES.md.\n"
)


@pytest.mark.parametrize(("part", "word"), [(p, w) for p, ws in PARTS.items() for w in ws])
def test_each_word_names_its_part(part: str, word: str) -> None:
    assert part not in missing_parts(f"- **{word.upper()}:** a file.")


def test_the_words_of_run_1_name_the_store() -> None:
    # Run 1 of v0.5.6 wrote "Data files", and the S2 of that version failed.
    assert missing_parts(FULL.replace("**Store:**", "**Data files:**")) == []


def test_a_missing_part_is_named() -> None:
    assert missing_parts(FULL) == []
    assert missing_parts(FULL.replace("- **Store:** state.json.\n", "")) == ["store"]
    assert missing_parts("") == list(PARTS)


def test_checks_run_pairs_each_check_with_its_output() -> None:
    events = [
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "ls"}},
                    {
                        "type": "tool_use",
                        "id": "b",
                        "name": "Bash",
                        "input": {"command": "nookku check"},
                    },
                ]
            },
        },
        {
            "type": "user",
            "message": {
                "content": [
                    {"type": "tool_result", "tool_use_id": "a", "content": "x"},
                    {
                        "type": "tool_result",
                        "tool_use_id": "b",
                        "content": [{"type": "text", "text": "Audit: exit 0\nPASS"}],
                    },
                ]
            },
        },
    ]
    # A system event can hold a text message, and a prompt event a text content.
    events += [{"type": "system", "message": "x"}, {"type": "user", "message": {"content": "y"}}]
    runs = checks_run(events)
    assert runs == [{"command": "nookku check", "output": "Audit: exit 0\nPASS"}]
    assert passed(runs[0]["output"])


def test_only_a_pass_line_passes() -> None:
    assert not passed("FAIL: The entry sent no reply.")
    assert not passed("PASSED")
    assert passed("Reply: hi\n  PASS  \n")


def test_the_example_argument() -> None:
    assert example_of([]) == "toy-shop-full"
    assert example_of(["toy-shop-ts"]) == "toy-shop-ts"
    for argv in (["toy-shop"], ["toy-shop-ts", "x"]):
        with pytest.raises(SystemExit):
            example_of(argv)


def test_the_typescript_copy_has_no_entry_and_links_the_packages(tmp_path: Path) -> None:
    # The proof of #727 installs the npm packages in a temporary folder, with no model call.
    calls: list[Path] = []

    def install(packages: Path) -> None:
        calls.append(packages)
        (packages / "node_modules" / "zod").mkdir(parents=True)

    shop = prepare("toy-shop-ts", tmp_path, install)
    names = sorted(p.name for p in shop.iterdir())
    assert names == [
        "RULES.md",
        "app.mts",
        "node_modules",
        "services.mts",
        "state.json",
        "stock.json",
    ]
    assert calls == [tmp_path / "npm"]
    assert (shop / "node_modules").resolve() == (tmp_path / "npm" / "node_modules").resolve()
    assert (tmp_path / "state.json").is_file() and (tmp_path / "stock.json").is_file()
    # The files of the project leave out the packages.
    assert sorted(files(shop)) == sorted(n for n in names if n != "node_modules")


def test_the_python_copy_installs_nothing(tmp_path: Path) -> None:
    def install(packages: Path) -> None:
        raise AssertionError("no install for the Python app")

    shop = prepare("toy-shop-full", tmp_path, install)
    assert not {"entry.py", "APP_SPEC.md", "README.md", "node_modules"} & {
        p.name for p in shop.iterdir()
    }
    assert (shop / "app.py").is_file()


def test_the_results_name_the_packaged_helper() -> None:
    helper = node_helper.body().decode("utf-8")
    assert kept_file(HELPER, helper) == "[the bytes of src/nookku/helpers/contract.mjs]"
    assert kept_file(HELPER, "changed") == "changed"
    assert kept_file(".nookku/entry.mjs", helper) == helper


def test_the_session_can_get_the_node_helper() -> None:
    allowed = next(t for t in TOOLS if t.startswith("--allowedTools="))
    assert "Bash(nookku setup --node-helper)" in allowed.split("=", 1)[1].split(",")
