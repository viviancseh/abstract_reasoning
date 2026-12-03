# abstract_reasoning
#### (Repository version 0.1.0)

### Organization
This project is divided into four sub-projects, each with its own python environment:

- experiment-ANNs: version of the experiment that tests Artificial Neural Networks
- experiment-Lab: in-lab version of the experiment run with human participants
- experiment-Online: online version of the experiment run with human participants (slightly different task design as the lab experiment)
- analysis: analysis code for [this preprint](https://arxiv.org/abs/2508.10057)

### Download the dataset
The raw EEG, eye-tracking and behavioral data (BIDS, about 65 GB, 25 participants) are public on
[Figshare](https://uvaauas.figshare.com/articles/dataset/Raw_Data/29573534). The downloader in
`analysis/` fetches all of it or any subset, and needs no account or token. To set it up, see the
[analysis README](analysis/README.md) (`uv sync`, then `uv pip install -e . --no-deps`), then run it from `analysis/`:

```bash
# Full-screen browser: pick participants, sessions and files, then download
.venv/bin/python scripts/download_dataset.py

# Is Figshare reachable, and is this the latest dataset version?
.venv/bin/python scripts/download_dataset.py check

# What is there: participants, sessions and sizes per data type
.venv/bin/python scripts/download_dataset.py list --subject 1

# Download a selection without the browser (shows the files and asks first)
.venv/bin/python scripts/download_dataset.py download --subject 1 --session 1 --data-type eeg --output raw-BIDS
```

In the browser, use the arrow keys to move and open folders, Space to select, `/` to filter (text, glob or,
with Ctrl+R, a regular expression), `s` to sort, `a`/`u` to select or unselect everything shown, and `d`
to download. Esc asks before quitting, and `?` lists every key.

Downloads show live progress and are checked against Figshare's MD5 sums. They resume where they stopped,
and files already there are skipped, so rerunning a command is safe. Each download writes a
`.download.json` manifest of what was fetched. `--help` on any command lists every option. Full details:
[dataset download guide](analysis/docs/DATASET_DOWNLOAD.md).

### Possible citations
#### Main preprint
Pinier, C., Vargas, S. A., Steeghs-Turchina, M., Matzke, D., Stevenson, C. E., & Nunez, M. D. (2025). [Large Language Models Show Signs of Alignment with Human Neurocognition During Abstract Reasoning.](https://arxiv.org/abs/2508.10057) arXiv preprint arXiv:2508.10057.

####  2026 ICLR Workshop - From Human Cognition to AI Reasoning
Pinier, C., Vargas, S. A., Steeghs-Turchina, M., Matzke, D., Stevenson, C. E., & Nunez, M. (2026, March 6). Large language models show signs of alignment with human neurocognition during abstract reasoning [Poster session]. *ICLR 2026 Workshop - From Human Cognition to AI Reasoning: Models, Methods, and Applications*. [PDF](https://openreview.net/pdf?id=gyoSN8k9vR)

#### 2025 CCN conference publication
Pinier, C., Stevenson, C. E., & Nunez, M. D. (2025). Moderate evidence for large language models reflecting human neurocognition during abstract reasoning [Poster session]. *Cognitive Computational Neuroscience (CCN) 2025*, Amsterdam, Netherlands. [PDF](https://2025.ccneuro.org/abstract_pdf/Pinier_2025_Moderate_evidence_large_language_models_reflecting.pdf)

<!-- #### 2024 CCN conference publication
Pinier, C., Stevenson, C. E., & Nunez, M. D. (2024). Are large language models tools to understand human neurocognition during abstract reasoning? [Poster session]. *Cognitive Computational Neuroscience (CCN) 2024*, MIT, Cambridge, MA, USA. [PDF](https://2024.ccneuro.org/pdf/123_Paper_authored_Are-LLMs-tools-to-understand-human-neurocognition-during-abstract-reasoning.pdf) -->

