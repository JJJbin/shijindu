"""Each local account starts with an empty project list."""
from pathlib import Path
import json
import sqlite3
from contextlib import closing

import os
DATA = (Path(os.environ["LOCALAPPDATA"])/"Shijindu" if os.name=="nt" else
        Path.home() / "Library/Application Support/Shijindu")
DB = DATA / "library.sqlite3"


def folders():
    if not DB.exists():
        return {}
    with closing(sqlite3.connect(DB.as_uri()+"?mode=ro",uri=True)) as cx:
        row = cx.execute("SELECT value FROM meta WHERE name='folders'").fetchone()
        return json.loads(row[0]) if row else {}
