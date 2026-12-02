"""İsabet raporu; python -m app evaluate ile aynıdır. Kullanım: python scripts/evaluate.py [--days 7]"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.cli import main  # noqa: E402

sys.exit(main(["evaluate", *sys.argv[1:]]))
