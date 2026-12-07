from __future__ import annotations

import sys
from pathlib import Path


ANALYSIS_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = ANALYSIS_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from ar_analysis.figshare.api import main


if __name__ == "__main__":
    main()
