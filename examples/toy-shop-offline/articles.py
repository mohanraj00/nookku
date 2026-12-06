"""The articles of the toy shop: a local SQLite file, and the read of one article. Standard
library only.

The repo keeps the articles as text in articles.sql. This command makes articles.db from it:

usage: python3 articles.py
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = HERE / "articles.db"
QUERY = "SELECT locator, text FROM articles WHERE topic = ?"


def build() -> None:
    """Make articles.db again from articles.sql."""
    DB.unlink(missing_ok=True)
    with closing(sqlite3.connect(DB)) as db:
        db.executescript((HERE / "articles.sql").read_text(encoding="utf-8"))


def read(topic: str) -> dict[str, str]:
    """The article of a topic: its locator and its text."""
    with closing(sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True)) as db:
        row = db.execute(QUERY, (topic,)).fetchone()
    if row is None:
        raise LookupError(f"no article for the topic {topic}")
    return {"locator": row[0], "text": row[1]}


if __name__ == "__main__":
    build()
