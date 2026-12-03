# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "requests>=2.31",
#     "rich>=13.7.1",
#     "rich-argparse>=1.8.0",
#     "textual>=1.0",
# ]
# ///
"""Download public participant/session/modality subsets from the study's Figshare dataset.

Runs on its own, without the analysis environment:
    uv run analysis/scripts/download_dataset.py
or inside it:
    .venv/bin/python scripts/download_dataset.py
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from ar_analysis.figshare.download import main

if __name__ == '__main__':
    main()
