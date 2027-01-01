"""Write the scripts and the answer keys of the workload from its seed.

`python workload.py FOLDER` writes scripts/ and keys/ in FOLDER. The expected answers come from
the rules of the shop in this file, not from the agent or the service.
"""

import json
import random
import sys
from pathlib import Path

SEED = "872"
ATTEMPTS = 200
STOCK = 20


def rows() -> dict[str, list[tuple[str, int]]]:
    """Each message of each operation, with its expected value."""
    chance = random.Random(SEED)
    lookup = chance.sample(range(1000), ATTEMPTS)
    reserve = [(n, chance.randint(1, 9)) for n in chance.sample(range(1000), ATTEMPTS)]
    return {
        "lookup": [(f"Look up sku-{n}.", 100 + n) for n in lookup],
        "reserve": [(f"Reserve {count} of sku-{n}.", STOCK - count) for n, count in reserve],
    }


def write(folder: Path) -> None:
    for name, found in rows().items():
        for part in ("scripts", "keys"):
            (folder / part).mkdir(parents=True, exist_ok=True)
        script = "".join(json.dumps({"said": said}) + "\n" for said, _ in found)
        (folder / "scripts" / f"{name}.jsonl").write_text(script, encoding="utf-8")
        answers = [{"question": said, "answer": value} for said, value in found]
        key = {"source": f"the rules of the toy catalogue, seed {SEED}", "version": "1"}
        text = json.dumps(key | {"answers": answers}, indent=1) + "\n"
        (folder / "keys" / f"{name}.json").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    write(Path(sys.argv[1]))
