# Figshare Dataset Tools

Utilities for managing the Figshare record for the abstract reasoning BIDS
dataset. The main module is `ar_analysis.figshare.api`.

Run commands from the `analysis/` directory:

```bash
uv run python -m ar_analysis.figshare.api --help
```

The legacy script path is kept as a thin wrapper, so existing commands still
work:

```bash
uv run python scripts/figshare_api.py --help
```

## Authentication

Uploads and article administration read a Figshare token from either (public downloads do not):

- `FIGSHARE_TOKEN`
- `FIGSHARE_TOKEN_REF`, resolved with the 1Password `op` CLI

These can be set in the environment or in the repo `.secrets` file.

## Configuration

Non-secret defaults live in:

```text
config/figshare.toml
```

This file controls the default article ID, API base URL, request timeouts,
upload retries/workers, rate-limit backoff, log directory, remote file statuses,
and local macOS/cache file exclusions.

CLI flags still take precedence for values exposed as arguments, such as
`--article-id`, `--retries`, `--upload-workers`, and `--log-file`.

## Common Workflows

List remote files:

```bash
uv run python -m ar_analysis.figshare.api --list
```

Compare local BIDS files against Figshare:

```bash
uv run python -m ar_analysis.figshare.api \
  "/path/to/raw-BIDS" \
  --compare \
  --compare-output figshare_compare.tsv
```

Delete all remote files only:

```bash
uv run python -m ar_analysis.figshare.api \
  --delete-only \
  --yes
```

Resume an interrupted upload:

```bash
uv run python -m ar_analysis.figshare.api \
  "/path/to/raw-BIDS" \
  --resume-upload \
  --upload-workers 4
```

Replace remote files whose name matches a local file but whose size/checksum or
file status indicates a failed upload:

```bash
uv run python -m ar_analysis.figshare.api \
  "/path/to/raw-BIDS" \
  --resume-upload \
  --replace-mismatched \
  --dry-run
```

Run without `--dry-run` after checking the planned replacement list.

Upload from scratch after deleting existing remote files:

```bash
uv run python -m ar_analysis.figshare.api \
  "/path/to/raw-BIDS" \
  --yes \
  --upload-workers 4
```

Publish after uploads have completed and Figshare integrity checks have
settled:

```bash
uv run python -m ar_analysis.figshare.api --publish --list
```

## Downloads

Public downloads do not require credentials. Use the dedicated command-line tool
(`cli.py`, with rich help and progress; `browser.py`, a full-screen
browser of the folder tree) to check that the dataset is online, see
what's available, and download a participant/session/modality selection with
filename filters, checksum verification and resumable directory downloads:

```bash
.venv/bin/python scripts/download_dataset.py          # full-screen browser, in a terminal
.venv/bin/python scripts/download_dataset.py check
.venv/bin/python scripts/download_dataset.py list --subject 1
.venv/bin/python scripts/download_dataset.py \
  download --subject 1 --session 2 --data-type eeg --output /path/to/raw-BIDS --dry-run
```

Remove `--dry-run` to download the selected files. Data types include `eeg`, `behavioral` and `eye-tracking`; the eye files
are recognized by filename even though they live under `eeg/`.

The existing commands remain supported, retaining ZIP output by default:

```bash
.venv/bin/python scripts/figshare_api.py \
  --download-subject 1 --download-session 2 --data-type behavioral \
  --output subset.zip
```

See [the download guide](../../../docs/DATASET_DOWNLOAD.md) for full examples,
file globs, shared metadata behavior, version pinning and Python usage.

## Metadata

Update the article description and keywords:

```bash
uv run python -m ar_analysis.figshare.api \
  --update-metadata \
  --description-file ../docs/dataset_description.md \
  --keywords BIDS EEG "eye tracking" "abstract reasoning"
```

Description input format defaults to `auto`:

- `.md` / `.markdown` files are converted to HTML
- `.html` / `.htm` files are sent as HTML
- other text files are converted to simple HTML paragraphs

Use `--description-format markdown`, `html`, or `text` to override this.

## Operational Notes

- Remote file paths are preserved by uploading each file with its BIDS-relative
  POSIX path as the Figshare file name.
- macOS metadata files are ignored during upload: `.DS_Store`, `Thumbs.db`, and
  `._*` AppleDouble files.
- Figshare file status `ic_checking` is treated as present but pending, not as
  failed. Wait for these checks to finish before publishing.
- API failures include Figshare `message`, `error`, and `code` fields when the
  API returns them.
- HTTP 429 rate-limit responses are retried with backoff.

## Logs

Logs are written under:

```text
analysis/src/ar_analysis/figshare/logs/
```

Pass `--log-file /path/to/log.txt` to choose a different location.
