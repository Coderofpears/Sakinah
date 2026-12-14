"""Seed Supabase with the 250 generated forum threads.

The corpus is produced by ``scripts/or_generate.py`` and deepened by
``scripts/or_deepen.py``. Both files are committed with the repo, so this
seeder is deterministic and does not need an API key. It inserts the posts and
all ten comments per thread, including the nested parent links.

Usage:
    $env:PGDSN = "..."
    python scripts/seed_demo.py
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from or_generate import insert_rows  # noqa: E402

if __name__ == "__main__":
    if not os.environ.get("PGDSN"):
        raise SystemExit("set PGDSN to the Supabase Postgres connection string")
    insert_rows()
