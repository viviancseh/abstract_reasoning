"""Download public participant/session/modality subsets from the study's Figshare dataset."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from ar_analysis.figshare.download import main

if __name__ == '__main__':
    main()
