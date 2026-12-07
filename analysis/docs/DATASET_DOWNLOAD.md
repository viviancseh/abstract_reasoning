# Download a participant, session or data type

The public dataset is on [Figshare](https://uvaauas.figshare.com/articles/dataset/Raw_Data/29573534).
No account, token or 1Password access is needed for downloads. The downloader
uses the public file manifest and requests only the selected files, rather than
downloading a full archive and discarding unwanted contents.

## Two ways to run it

**On its own (no analysis environment).** The script declares its four dependencies
(requests, rich, rich-argparse, textual) in an inline
[script metadata](https://packaging.python.org/en/latest/specifications/inline-script-metadata/)
block, so [uv](https://docs.astral.sh/uv/) can run it straight from a fresh clone, in a small
cached environment, without installing the analysis project (several GB):

```bash
uv run analysis/scripts/download_dataset.py            # from the repository root
```

**From the analysis environment.** The same script runs with the analysis Python, which already
has these libraries. The examples below use this form, from the repository's `analysis/` directory;
replace `.venv/bin/python scripts/...` with `uv run analysis/scripts/...` to run them standalone.

`download_dataset.py --help` lists the commands; `download_dataset.py <command> --help`
lists each command's options.

| Command | What it does |
|---|---|
| `interactive` | Full-screen browser of the whole folder tree: select, filter, sort and download. What you get with no arguments in a terminal. |
| `check` | Checks that Figshare's API and file downloads respond, and shows the published version, size and participants. With `--output`, compares the selected files with a local copy. |
| `list` | Shows what's available: one row per participant and session with EEG, eye-tracking and behaviour sizes, or every file with `--files`. With `--output`, marks what's already downloaded. |
| `download` | Downloads the selection with progress bars. The default command: options without a command mean `download`. |

## Interactive browser

```bash
.venv/bin/python scripts/download_dataset.py
.venv/bin/python scripts/download_dataset.py interactive --output /path/to/raw-BIDS
```

In a terminal, running the script with no arguments opens a full-screen browser
of the whole dataset as a folder tree (participants, sessions, `eeg/` and `beh/`
folders, files), with type, file count, size and, for the destination folder,
what's already there (✓ present, partial, ≠ differs). `--output` sets the
destination; `o` changes it inside the browser.

| Key | Does |
|---|---|
| ↑ ↓ PgUp PgDn Home End | Move |
| → or `l` | Open a folder; again: go into it |
| ← or `h` | Close a folder, or go to the parent |
| Enter · `e` · `c` | Open or close · open all · close all |
| Space | Select or unselect the row and move down; on a folder, every file it shows |
| `a` · `u` · `i` | Select all · unselect all · invert (of what the filter shows) |
| `/` | Filter: text anywhere in the path, or a glob such as `*_events.tsv`; Enter keeps it, Esc clears it |
| `Ctrl+R` | Switch the filter between text/glob and a regular expression (case-insensitive, searched anywhere in the path), e.g. `^sub-0[12]/ses-03/.*_(events\|beh)\.tsv$`. An invalid pattern is flagged in red and the last valid one stays applied |
| `t` | Data type: all, EEG, eye tracking, behaviour, metadata |
| `s` (or click a column title) | Sort: name, size ↓, size ↑, type |
| `o` · `d` | Destination folder · download the selection (asks first) |
| `?` | Every key |
| Esc or `q` | Quit (asks first) |

The status line shows how many files are selected, their size, how much of it is
still to download, the filter and sort, and the destination. `d` asks for
confirmation, then the browser closes and the download runs in the terminal with
progress bars; afterwards it offers to go back to the browser. The browser
selects exactly the files you tick: dataset metadata (README, participants.tsv)
is only included if you select it. Without a terminal, such as in a script or a
pipe, no browser is opened: no arguments only prints the help.

## Check that the dataset is online

```bash
.venv/bin/python scripts/download_dataset.py check
```

This prints whether the API and the download host answer (with response times),
the dataset title, DOI, published version (and whether it is the latest), file
count, total size and number of participants and sessions. It exits with status 1
if Figshare can't be reached.

Compare a local copy with what's published (sizes; add `--verify` to check MD5s):

```bash
.venv/bin/python scripts/download_dataset.py \
  check --output /path/to/raw-BIDS --subject 6
```

## See what's available

```bash
.venv/bin/python scripts/download_dataset.py list
.venv/bin/python scripts/download_dataset.py list --subject 6 --output /path/to/raw-BIDS
.venv/bin/python scripts/download_dataset.py list --subject 1 --session 1 --files
```

Unknown participants or sessions fail with a pointer to `list`, rather than
selecting everything.

## Preview, then download

```bash
.venv/bin/python scripts/download_dataset.py \
  download --subject 6 --session 3 --output /path/to/raw-BIDS --dry-run
.venv/bin/python scripts/download_dataset.py \
  download --subject 6 --session 3 --output /path/to/raw-BIDS
```

The preview lists the exact files, sizes and which are already in the destination.
It fetches only the public article metadata, not file contents.

The download asks for confirmation (number of files and size still to fetch)
when run in a terminal; `--yes` skips the question, and it is never asked when
the output isn't a terminal (scripts, CI). In a terminal, two progress bars show
the whole selection and the current file, each with size, speed and time left,
and a line is printed as each file finishes. Files already present are checked
and not counted as transfer. Without a terminal, the progress is plain lines.
Ctrl-C stops cleanly: partial files are kept and the same command resumes them.

## Examples

One participant, all available sessions and data types:

```bash
.venv/bin/python scripts/download_dataset.py \
  download --subject 1 --output /path/to/raw-BIDS
```

Only eye tracking:

```bash
.venv/bin/python scripts/download_dataset.py \
  download --subject 1 --session 2 --data-type eye-tracking --output /path/to/raw-BIDS
```

EEG and behavioral files for multiple participants/sessions:

```bash
.venv/bin/python scripts/download_dataset.py \
  download --subject 1 2 --session 1 2 --data-type eeg behavioral --output /path/to/raw-BIDS
```

Exactly the behavioral TSV, without added shared metadata:

```bash
.venv/bin/python scripts/download_dataset.py \
  download --subject 1 --session 1 --data-type behavioral \
  --include '*_beh.tsv' --no-metadata --output /path/to/behavior-only
```

Select filenames or exclude a large file type:

```bash
.venv/bin/python scripts/download_dataset.py \
  download --subject 1 --include '*_events.tsv' '*_channels.tsv' --output /path/to/annotations

.venv/bin/python scripts/download_dataset.py \
  download --subject 1 --exclude '*.bdf' --output /path/to/without-eeg-signals
```

Pin a published version and create a ZIP instead of a directory:

```bash
.venv/bin/python scripts/download_dataset.py \
  download --version 5 --subject 1 --session 1 --data-type behavioral \
  --format zip --output /path/to/sub-01_ses-01_behavioral.zip
```

With no selection filters, `download` selects the whole public dataset (about
65 GB); the confirmation and `--dry-run` show its size first. Running the script
with no arguments only prints the help.

The interface before the commands existed still works: options without a
command mean `download`, and the older spellings `--download-subject`,
`--download-session`, `--download-data-type`, `--include-glob`, `--exclude-glob`
and `--list` (for `--dry-run`) are still accepted.

## Filter behavior

| Option | Meaning |
|---|---|
| `--subject`, `--participant` | One or more participant IDs; accepts `1` or `sub-01` |
| `--session` | One or more session IDs; accepts `2` or `ses-02` |
| `--data-type`, `--modality` | `eeg`, `behavioral` (`beh`), `eye-tracking` (`et`, `eye`) |
| `--include` | One or more quoted, case-sensitive filename/path glob patterns |
| `--exclude` | Excluded patterns; take precedence over everything, including added metadata |
| `--no-metadata` | Do not add shared metadata outside the matching file set |
| `--folder-path` | Optional exact BIDS folder prefix |
| `--version` | Published Figshare version; defaults to latest |
| `--format` | `directory` (default) or `zip` |

Values within one filter are combined with OR; different filters are combined
with AND. A session filter without participants selects those sessions across
all available participants. Multiple participants and sessions select available
combinations; a missing session for one participant does not invent files for it.
Unknown IDs and empty selections fail explicitly, rather than falling back to a
full download. Globs match either the BIDS-relative path or the basename; `*`
can match `/`, and matching is case-sensitive. Quote globs to prevent expansion
by your shell. These options select **files**, not rows or channels within files.

Eye recordings in this particular dataset are stored under `eeg/`, with
`recording-eye1_physio` and `recording-eye1_physioevents` filenames. The helper
classifies these as eye tracking before considering the EEG folder. Consequently,
`--data-type eeg` excludes eye tracking; `--data-type eye-tracking` includes its
sample/event tables and JSON sidecars. EEG selection includes the BDF, EEG JSON,
channels and EEG event annotations. Behavioral selection includes its TSV and JSON.

## BIDS metadata and integrity

By default, the helper adds the dataset description, README, participants tables,
and session/scans metadata applicable to the selected files. Modality JSON files
are included by modality selection. An exact `--include` filter can exclude a
modality JSON: include a second glob if you need it as well.

Downloaded files are byte-for-byte originals with unchanged BIDS-relative paths.
Shared metadata tables are **not rewritten** to remove other participants,
sessions or modalities. A subset is therefore not guaranteed to pass a full BIDS
validator without further curation. `--no-metadata` gives an exact filtered file
set. The helper does not convert signals, filter behavioral rows or preprocess EEG.

Each transfer checks byte count and the remote MD5 when available. Final file
paths are installed atomically after verification. Directory downloads:

- Skip existing files whose size/checksum match the remote manifest.
- Refuse to replace different existing files unless `--overwrite` is provided.
- Resume interrupted `.part` files using HTTP Range. If the server ignores Range,
  restart that partial file safely. Failed verification never replaces a final file.
- Retry interrupted transfers up to `--retries` attempts (default 3).

ZIP downloads verify each member before adding it and replace the final archive
only after completion. Restarting a failed ZIP run rebuilds the archive; use a
directory download for resumption across separate invocations. An existing ZIP
requires `--overwrite` to replace it.

A sibling `raw-BIDS.download.json` (or `subset.zip.download.json`) records the
article/version, selected IDs and paths, filters, expected MD5, downloaded hashes,
timestamps and per-file status. It sits **outside** the BIDS directory. It describes
the latest download attempt, not all unrelated files already in the destination;
reusing a directory with different filters adds files and never prunes old ones.
For a clean reproducible subset, choose a fresh destination and pin `--version`.

## Existing Figshare command compatibility

The original `figshare_api.py` download flags route to the same public downloader:

```bash
.venv/bin/python scripts/figshare_api.py \
  --download-subject 1 --download-session 2 --data-type eeg --dry-run
```

That entry point retains ZIP output by default for compatibility. Add
`--format directory --output /path/to/raw-BIDS` for an extracted folder. Its
upload/delete/metadata-editing operations still require authentication. Download
flags cannot be mixed with those modifying operations. Download manifests replace
the older download logging path; `--log-file` remains for administrative operations.

For Python/notebook code, the same selection and transfer functions are available:

```python
from ar_analysis.figshare.download import public_article, select_files, download_selection

article = public_article(29573534, version=5)
filters = dict(subjects=[1], sessions=[2], data_types=['eeg'])
selected = select_files(article['files'], **filters)
# Inspect selected before downloading; paths, sizes and checksums are available.
manifest = download_selection(article, selected, '/path/to/raw-BIDS', selection=filters)
```

## Validation

Selection was checked against the actual public version-5 manifest. An 11,581-byte
behavioral TSV for participant 1/session 1 was downloaded and verified against
Figshare's MD5; a repeated run skipped the verified file. Offline tests cover
selection, eye/EEG separation, interrupted transfer recovery, corrupt responses,
path traversal, atomic replacement, ZIP membership and credential-free routing.
No bulk EEG or eye-tracking download was performed during implementation.

The command-line interface (2026-12-03) was run against version 5: `check`
reached the API and the download host and compared a local sub-06 copy; `list`
summarised participant 6's five sessions; `download` fetched participant 6's
session 1–2 eye tracking (17 files, 32.9 MB) with live progress in a terminal,
and session 5's eye tracking without a terminal, then reran it to confirm that
all files were verified and skipped. Sub-06 session 3 (0.66 GiB, EEG included)
was downloaded earlier with the same library. The browser was driven
headless with Textual's test pilot on the real version-5 file list (1349 files;
opening every folder gives 1698 rows in 0.27 s, and space with everything open
takes 0.09 s), and in a pseudo-terminal: a glob filter, select all, download with
progress (sub-06 session 5 behaviour), then quitting from "Back to the browser?".
`tests/test_figshare_cli.py` covers the commands, the older spellings, local
comparison, progress accounting and the browser's keys (folders, selection,
filter, data type, sort, quit and download confirmation).
