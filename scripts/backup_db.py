import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "instance" / "isos_ai.db"
BACKUPS = ROOT / "backups"
KEEP = 30


def main() -> int:
    if not DB.exists():
        print(f"База данных не найдена: {DB}")
        return 1
    BACKUPS.mkdir(exist_ok=True)
    target = BACKUPS / f"isos_ai_{datetime.now():%Y-%m-%d_%H-%M-%S}.db"
    src, dst = sqlite3.connect(DB), sqlite3.connect(target)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    old = sorted(BACKUPS.glob("isos_ai_*.db"))[:-KEEP]
    for f in old:
        f.unlink()
    print(f"Резервная копия создана: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
