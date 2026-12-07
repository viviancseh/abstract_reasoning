"""Command-line interface for the public dataset on Figshare: check, list and download.

    download_dataset.py                            full-screen browser of the dataset (in a terminal)
    download_dataset.py check                      is Figshare reachable; what's published
    download_dataset.py list --subject 6           what's available, by participant and session
    download_dataset.py download --subject 6 --session 3 --output ~/data/raw-BIDS

``download`` is the default command, so the older form without a command still works.
No account or token is needed: everything uses the public API.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys
import time

import requests
from rich import box
from rich.console import Console
from rich.filesize import decimal as size
from rich.panel import Panel
from rich.progress import (BarColumn, DownloadColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn,
                           TimeRemainingColumn, TransferSpeedColumn)
from rich.prompt import Confirm
from rich.table import Table
from rich_argparse import RawDescriptionRichHelpFormatter

from ar_analysis.figshare import download as dl

console = Console(highlight=False)
COMMANDS = ("interactive", "check", "list", "download")
TYPES = ("eeg", "eye-tracking", "behavioral")
TYPE_LABEL = {"eeg": "EEG", "eye-tracking": "Eye tracking", "behavioral": "Behaviour"}

EXAMPLES = """\
[b]Examples[/b]
  [dim]# full-screen browser: the whole tree; arrows, space to select, / to filter, d to download[/dim]
  download_dataset.py
  [dim]# is the dataset online, and which version is published?[/dim]
  download_dataset.py check
  [dim]# what does participant 6 have, per session and data type?[/dim]
  download_dataset.py list --subject 6
  [dim]# preview, then download one session[/dim]
  download_dataset.py download --subject 6 --session 3 --output ~/data/abstract_reasoning/raw-BIDS --dry-run
  download_dataset.py download --subject 6 --session 3 --output ~/data/abstract_reasoning/raw-BIDS
  [dim]# which selected files are already in a local copy?[/dim]
  download_dataset.py check --output ~/data/abstract_reasoning/raw-BIDS --subject 6

Run [b]download_dataset.py <command> --help[/b] for each command's options.
"""

FILTER_HELP = """\
[b]Filters[/b]: values within one filter are OR'ed (--session 1 2 = session 1 or 2); different filters
are AND'ed; --exclude always wins. Dataset, participant and session metadata files are added for
the selected participants and sessions unless --no-metadata is given.
"""


# ---------------------------------------------------------------- arguments

def _formatter(prog):
    return RawDescriptionRichHelpFormatter(prog, max_help_position=34)


def _common(parser):
    g = parser.add_argument_group("Dataset")
    g.add_argument("--article-id", type=int, default=dl.DEFAULT_ARTICLE, metavar="ID",
                   help=f"Figshare article (default: %(default)s, the study's raw data).")
    g.add_argument("--version", type=int, metavar="N", help="Published version (default: the latest).")
    g.add_argument("--retries", type=int, default=3, metavar="N", help="Attempts per request (default: %(default)s).")


def _filters(parser):
    g = parser.add_argument_group("Select data")
    g.add_argument("--subject", "--participant", nargs="+", default=[], dest="subjects",
                   metavar="ID", help="Participants: 1 2 or sub-01 sub-02.")
    g.add_argument("--session", nargs="+", default=[], dest="sessions", metavar="ID",
                   help="Sessions: 1 2 or ses-01; for every selected participant.")
    g.add_argument("--data-type", "--modality", nargs="+", default=[], dest="data_types",
                   choices=sorted(dl.ALIASES), metavar="TYPE",
                   help="eeg, eye-tracking (et, eye) or behavioral (beh).")
    g.add_argument("--include", nargs="+", default=[], metavar="GLOB",
                   help="Only files whose path or name matches (quote the globs).")
    g.add_argument("--exclude", nargs="+", default=[], metavar="GLOB",
                   help="Leave out files whose path or name matches, e.g. '*.bdf'.")
    g.add_argument("--no-metadata", action="store_true",
                   help="Don't add dataset, participant and session metadata files.")
    g.add_argument("--folder-path", metavar="PATH", help="Only files under this remote folder, e.g. sub-01/ses-02/beh.")
    # older spellings, still accepted but left out of the help
    for flag, dest, extra in (("--download-subject", "subjects", {}), ("--download-session", "sessions", {}),
                              ("--download-data-type", "data_types", {"choices": sorted(dl.ALIASES)}),
                              ("--include-glob", "include", {}), ("--exclude-glob", "exclude", {})):
        parser.add_argument(flag, nargs="+", dest=dest, default=argparse.SUPPRESS, help=argparse.SUPPRESS, **extra)


def _download_options(parser):
    g = parser.add_argument_group("Download")
    g.add_argument("--output", "-o", type=Path, default=Path("raw-BIDS"), metavar="DIR",
                   help="Destination folder (or .zip file with --format zip; default: ./raw-BIDS).")
    g.add_argument("--format", choices=("directory", "zip"), default="directory",
                   help="Write a BIDS folder (default) or one ZIP archive.")
    g.add_argument("--dry-run", action="store_true", help="Show what would be downloaded, and transfer nothing.")
    parser.add_argument("--list", action="store_true", dest="dry_run", help=argparse.SUPPRESS)   # older spelling
    g.add_argument("--overwrite", action="store_true",
                   help="Replace local files that differ from Figshare (normally an error).")
    g.add_argument("--yes", "-y", action="store_true", help="Don't ask for confirmation before downloading.")


def build_arg_parser():
    """The download command's options on their own (the pre-subcommand interface)."""
    parser = argparse.ArgumentParser(prog="download_dataset.py download", formatter_class=_formatter,
                                     description="Download selected files from the public dataset.\n\n" + FILTER_HELP)
    _filters(parser); _download_options(parser); _common(parser)
    return parser


def build_cli():
    parser = argparse.ArgumentParser(
        prog="download_dataset.py", formatter_class=_formatter, epilog=EXAMPLES,
        description="Check, browse and download the study's public BIDS dataset on Figshare "
                    "(raw EEG, eye tracking and behaviour). No account or token needed.")
    sub = parser.add_subparsers(dest="command", title="Commands", metavar="COMMAND")
    p = sub.add_parser("interactive", formatter_class=_formatter,
                       help="Full-screen browser: the whole tree, select, filter, sort, download (the default in a terminal).",
                       description="Browse the whole dataset as a folder tree: arrow keys move, space selects and "
                                   "moves down, / filters, t picks a data type, s sorts, d downloads, ? shows every "
                                   "key, Esc quits (after asking). Downloads run with progress, then you can go back.")
    p.add_argument("--output", "-o", type=Path, metavar="DIR", help="Folder offered as the destination.")
    _common(p)
    p = sub.add_parser("check", formatter_class=_formatter, help="Check that the dataset is online and what's published.",
                       description="Check that Figshare's API and file downloads are reachable, and show the published "
                                   "version. With --output, compare the selected files with a local copy (by size; "
                                   "--verify also checks MD5s).\n\n" + FILTER_HELP)
    _filters(p)
    g = p.add_argument_group("Local copy")
    g.add_argument("--output", "-o", type=Path, metavar="DIR", help="Local BIDS folder to compare with.")
    g.add_argument("--verify", action="store_true", help="Also check MD5 checksums of local files (slower).")
    _common(p)
    p = sub.add_parser("list", formatter_class=_formatter, help="Show what's available, by participant and session.",
                       description="Show the published data: one row per participant and session, with sizes per data "
                                   "type, or every file with --files. With --output, mark what's already "
                                   "downloaded.\n\n" + FILTER_HELP)
    _filters(p)
    g = p.add_argument_group("Display")
    g.add_argument("--files", action="store_true", help="List individual files instead of the summary.")
    g.add_argument("--output", "-o", type=Path, metavar="DIR", help="Local BIDS folder: mark files already there.")
    _common(p)
    p = sub.add_parser("download", formatter_class=_formatter, help="Download selected files (options without a command mean download).",
                       description="Download selected files, with progress. Transfers resume after an interruption, "
                                   "files are checked against Figshare's MD5s, and files already present and correct are "
                                   "skipped. A manifest (<output>.download.json) records what was fetched.\n\n" + FILTER_HELP)
    _filters(p); _download_options(p); _common(p)
    return parser


# ---------------------------------------------------------------- shared pieces

def _filters_of(args, metadata=True):
    return dict(subjects=args.subjects, sessions=args.sessions, data_types=args.data_types, include=args.include,
                exclude=args.exclude, include_metadata=metadata and not args.no_metadata, folder_path=args.folder_path)


def _fetch(args, session):
    if args.retries < 1:
        raise ValueError("--retries must be positive")
    with console.status("Fetching the file list from Figshare…", spinner="dots"):
        return dl.public_article(args.article_id, version=args.version, session=session, retries=args.retries)


def _sorted_key(name):
    sub, ses = dl.entities(name)
    num = lambda e: (0, int(e.split("-")[1])) if e and e.split("-")[1].isdecimal() else (1, e or "")
    return (num(sub), num(ses), name)


def _local_state(root, file, verify=False):
    """'present', 'differs', 'partial' or 'missing' for one remote file in a local folder."""
    try:
        path = dl.destination(root, file["name"])
    except ValueError:
        return "differs"
    if path.exists():
        if path.stat().st_size != int(file["size"]):
            return "differs"
        if verify and dl._expected_md5(file) and dl._digest(path)["md5"] != dl._expected_md5(file):
            return "differs"
        return "present"
    return "partial" if path.with_name(path.name + ".part").exists() else "missing"


def _header(article, selected=None):
    t = Table.grid(padding=(0, 2))
    t.add_column(style="dim"); t.add_column()
    t.add_row("Dataset", f"[b]{article.get('title', '?')}[/b]")
    t.add_row("Version", f"{article.get('version')}  ·  DOI {article.get('doi') or '–'}")
    if selected is not None:
        total = sum(int(f["size"]) for f in selected)
        t.add_row("Selected", f"[b]{len(selected)}[/b] of {len(article['files'])} files, [b]{size(total)}[/b]")
    console.print(Panel(t, border_style="blue", box=box.ROUNDED, expand=False))


def _hint_on_error(exc):
    msg = str(exc)
    if msg.startswith("Unknown or unavailable selection") or msg.startswith("No files match"):
        return msg + "\n[dim]Run [b]download_dataset.py list[/b] to see what's available.[/dim]"
    return msg


# ---------------------------------------------------------------- check

def cmd_check(args):
    ok = True
    with requests.Session() as session:
        t0 = time.perf_counter()
        try:
            article = _fetch(args, session)
        except requests.RequestException as exc:
            console.print(f"[red]✗ Figshare is not reachable:[/red] {exc}")
            return 1
        api_ms = (time.perf_counter() - t0) * 1000
        files = article["files"]
        latest = article.get("version")
        if args.version is not None:
            try:  # the latest published version, to say whether the requested one is current
                latest = dl.public_article(args.article_id, session=session, retries=args.retries).get("version")
            except requests.RequestException:
                latest = None
        rows = [("Figshare API", "[green]✓ reachable[/green]", f"{api_ms:.0f} ms")]
        # one tiny ranged request on the smallest file checks the download host too
        probe = min((f for f in files if f.get("download_url")), key=lambda f: int(f["size"]), default=None)
        if probe:
            try:
                t0 = time.perf_counter()
                with session.get(probe["download_url"], headers={"Range": "bytes=0-0"}, stream=True, timeout=30) as r:
                    r.raise_for_status()
                rows.append(("File downloads", "[green]✓ reachable[/green]", f"{(time.perf_counter() - t0) * 1000:.0f} ms"))
            except requests.RequestException as exc:
                ok = False
                rows.append(("File downloads", "[red]✗ failing[/red]", str(exc)[:60]))
        subs = defaultdict(set)
        for f in files:
            s, t = dl.entities(f["name"])
            if s: subs[s].add(t)
        version_note = ("latest" if latest == article.get("version")
                        else f"[yellow]latest is {latest}[/yellow]" if latest else "")
        t = Table(box=box.SIMPLE_HEAD, show_header=False, pad_edge=False)
        t.add_column(style="dim"); t.add_column(); t.add_column(style="dim")
        for r in rows: t.add_row(*r)
        t.add_row("Dataset", f"[b]{article.get('title', '?')}[/b]", f"article {article.get('id')}")
        t.add_row("Version", str(article.get("version")), version_note)
        t.add_row("Published", str(article.get("published_date", "–"))[:10], f"DOI {article.get('doi') or '–'}")
        t.add_row("Contents", f"{len(files)} files, {size(sum(int(f['size']) for f in files))}",
                  f"{len(subs)} participants, {sum(len(v - {None}) for v in subs.values())} sessions")
        console.print(t)
        if args.output:
            ok &= _compare_local(args, article)
    return 0 if ok else 1


def _compare_local(args, article):
    return compare_local(args.output.expanduser(), dl.select_files(article["files"], **_filters_of(args)), args.verify)


def compare_local(root, selected, verify=False):
    """Print how the selected files stand in a local folder; False if any differ from Figshare."""
    if not root.exists():
        console.print(f"[yellow]{root} doesn't exist yet[/yellow]: all {len(selected)} selected files "
                      f"({size(sum(int(f['size']) for f in selected))}) would be downloaded.")
        return True
    states = defaultdict(list)
    if verify:
        with Progress(TextColumn("Checking MD5s"), BarColumn(), TaskProgressColumn(), console=console,
                      transient=True) as prog:
            task = prog.add_task("", total=len(selected))
            for f in selected:
                states[_local_state(root, f, True)].append(f); prog.advance(task)
    else:
        for f in selected:
            states[_local_state(root, f)].append(f)
    t = Table(title=f"Local copy: {root}", title_justify="left", box=box.SIMPLE_HEAD)
    t.add_column("State"); t.add_column("Files", justify="right"); t.add_column("Size", justify="right")
    style = {"present": "green", "missing": "yellow", "partial": "cyan", "differs": "red"}
    note = {"present": "present" + (" (MD5 checked)" if verify else " (size matches)"),
            "missing": "missing", "partial": "partial (resumes on download)", "differs": "differs from Figshare"}
    for k in ("present", "partial", "missing", "differs"):
        if states[k]:
            t.add_row(f"[{style[k]}]{note[k]}[/{style[k]}]", str(len(states[k])),
                      size(sum(int(f["size"]) for f in states[k])))
    console.print(t)
    for f in states["differs"][:10]:
        console.print(f"  [red]≠[/red] {f['name']}")
    if states["differs"]:
        console.print("[dim]Files that differ are only replaced with download --overwrite.[/dim]")
    return not states["differs"]


# ---------------------------------------------------------------- list

def session_groups(files):
    """{(sub, ses): {"files": [...], "eeg": bytes, "eye-tracking": bytes, "behavioral": bytes}} for session data."""
    groups = defaultdict(lambda: {"files": [], **{k: 0 for k in TYPES}})
    for f in files:
        sub, ses = dl.entities(f["name"])
        if not sub or not ses:      # dataset- and participant-level metadata: only in file lists
            continue
        g = groups[(sub, ses)]
        g["files"].append(f)
        if dl.modality(f["name"]) in TYPES:
            g[dl.modality(f["name"])] += int(f["size"])
    return dict(sorted(groups.items(), key=lambda kv: _sorted_key(f"{kv[0][0]}/{kv[0][1]}/x")))


def summary_table(files, root=None):
    """One row per participant and session, with sizes per data type (and what's local, given a folder)."""
    groups = session_groups(files)
    t = Table(box=box.SIMPLE_HEAD, show_footer=True)
    t.add_column("Participant", footer="Total"); t.add_column("Session")
    for k in TYPES:
        total = sum(g[k] for g in groups.values())
        t.add_column(TYPE_LABEL[k], justify="right", footer=size(total) if total else "–")
    t.add_column("Files", justify="right", footer=str(sum(len(g["files"]) for g in groups.values())))
    if root: t.add_column("Local", justify="right")
    last = None
    for (sub, ses), g in groups.items():
        row = ["" if sub == last else f"[b]{sub}[/b]", ses] + [size(g[k]) if g[k] else "[dim]–[/dim]" for k in TYPES]
        row.append(str(len(g["files"])))
        if root:
            have = sum(_local_state(root, f) == "present" for f in g["files"])
            row.append("[green]✓ all[/green]" if have == len(g["files"]) else f"{have}/{len(g['files'])}" if have else "[dim]–[/dim]")
        t.add_row(*row); last = sub
    return t


def file_table(files, root=None):
    t = Table(box=box.SIMPLE_HEAD)
    t.add_column("File"); t.add_column("Type", style="dim"); t.add_column("Size", justify="right")
    if root: t.add_column("Local")
    mark = {"present": "[green]✓[/green]", "missing": "", "partial": "[cyan]partial[/cyan]", "differs": "[red]≠[/red]"}
    for f in sorted(files, key=lambda f: _sorted_key(f["name"])):
        row = [f["name"], TYPE_LABEL.get(dl.modality(f["name"]), "metadata"), size(int(f["size"]))]
        if root: row.append(mark[_local_state(root, f)] if root.exists() else "")
        t.add_row(*row)
    return t


def cmd_list(args):
    with requests.Session() as session:
        article = _fetch(args, session)
    selected = dl.select_files(article["files"], **_filters_of(args, metadata=args.files))
    root = args.output.expanduser() if args.output else None
    _header(article, selected)
    if args.files:
        console.print(file_table(selected, root))
        return 0
    console.print(summary_table(selected, root))
    console.print("[dim]Download a row with: download_dataset.py download --subject N --session M --output DIR[/dim]")
    return 0


# ---------------------------------------------------------------- download

class RichReporter(dl.Reporter):
    """An overall bar for the bytes still to fetch, and one for the current file."""

    def __init__(self, console):
        self.console = console
        self.live = console.is_terminal
        self.n = self.i = 0
        self.done = 0
        self.last_print = 0.0
        if self.live:
            self.progress = Progress(SpinnerColumn(), TextColumn("{task.description}", markup=True),
                                     BarColumn(bar_width=None), TaskProgressColumn(), DownloadColumn(),
                                     TransferSpeedColumn(), TimeRemainingColumn(compact=True, elapsed_when_finished=True),
                                     console=console, expand=True)

    def begin(self, files, total_bytes):
        self.n, self.total, self.t0 = len(files), total_bytes, time.perf_counter()
        if self.live:
            self.progress.start()
            self.all = self.progress.add_task(self._all_text(), total=total_bytes)
            self.cur = self.progress.add_task("", total=1, visible=False)

    def _all_text(self):
        return f"[b]All files[/b] [dim]({self.i}/{self.n})[/dim]"

    def _name(self, file):
        return file["name"].rsplit("/", 1)[-1]

    def file_start(self, file, received):
        if self.live:
            self.progress.update(self.cur, description=f"  {self._name(file)}", total=int(file["size"]),
                                 completed=received, visible=True)
            self.progress.update(self.all, completed=self.done + received)
        elif received:
            self.console.print(f"  resuming {file['name']} at {size(received)}")

    def file_bytes(self, file, received):
        if self.live:
            self.progress.update(self.cur, completed=received)
            self.progress.update(self.all, completed=self.done + received)
        elif time.perf_counter() - self.last_print > 10:   # plain logs: a line every 10 s
            self.last_print = time.perf_counter()
            self.console.print(f"  {self._name(file)}: {size(received)} of {size(int(file['size']))}")

    def file_verifying(self, file):
        if self.live:
            self.progress.update(self.cur, description=f"  [dim]checking[/dim] {self._name(file)}", visible=True,
                                 total=int(file["size"]), completed=int(file["size"]))

    def file_done(self, file, status):
        self.i += 1
        if status == "skipped_verified":
            # already here: take it out of the bytes still to fetch, so speed and time left stay honest
            self.total -= int(file["size"])
            mark, note = "[dim]=[/dim]", "[dim]already present, verified[/dim]"
        else:
            self.done += int(file["size"])
            mark, note = "[green]✓[/green]", size(int(file["size"]))
        if self.live:
            self.progress.update(self.all, total=max(self.total, 1), completed=self.done, description=self._all_text())
            self.progress.update(self.cur, visible=False)
            self.progress.console.print(f"{mark} {file['name']}  {note}")
        else:
            self.console.print(f"[{self.i}/{self.n}] {mark} {file['name']}  {note}")

    def retrying(self, file, attempt, error):
        self.console.print(f"[yellow]↻ {self._name(file)}: {error}; retrying (attempt {attempt + 1})[/yellow]")

    def end(self):
        if self.live:
            self.progress.stop()


def run(args):
    """Download (or with dry_run, preview) a selection; also called by figshare_api.py's download options."""
    retries = getattr(args, "retries", 3)
    if retries < 1:
        raise ValueError("--retries must be positive")
    with requests.Session() as session:
        article = _fetch(args, session)
        filters = _filters_of(args)
        selected = dl.select_files(article["files"], **filters)
        output = Path(args.output).expanduser()
        _header(article, selected)
        archive = args.format == "zip"
        if args.dry_run:
            t = Table(box=box.SIMPLE_HEAD)
            t.add_column("File"); t.add_column("Size", justify="right")
            if not archive: t.add_column("Local")
            mark = {"present": "[green]already here[/green]", "missing": "", "partial": "[cyan]resumes[/cyan]",
                    "differs": "[red]differs[/red]"}
            for f in selected:
                row = [f["name"], size(int(f["size"]))]
                if not archive: row.append(mark[_local_state(output, f)] if output.exists() else "")
                t.add_row(*row)
            console.print(t)
            console.print(f"[dim]Dry run: nothing downloaded. Destination: {output.resolve()} ({args.format}).[/dim]")
            return None
        todo = selected if archive or not output.exists() else [f for f in selected if _local_state(output, f) != "present"]
        need = sum(int(f["size"]) for f in todo)
        console.print(f"Destination: [b]{output.resolve()}[/b]"
                      + ("" if len(todo) == len(selected) else
                         f"  [dim]({len(selected) - len(todo)} files already there are checked, not re-downloaded)[/dim]"))
        if not getattr(args, "yes", False) and console.is_terminal and sys.stdin.isatty():
            if not Confirm.ask(f"Download {len(todo)} files ({size(need)})?", default=True, console=console):
                console.print("Nothing downloaded.")
                return None
        return transfer(article, selected, output, filters=filters, archive=archive, overwrite=args.overwrite,
                        retries=retries, session=session)


def transfer(article, selected, output, *, filters, archive=False, overwrite=False, retries=3, session=None):
    """Download with progress, then print what was fetched; returns the manifest path."""
    t0 = time.perf_counter()
    manifest = dl.download_selection(article, selected, output, selection=filters, archive=archive,
                                     overwrite=overwrite, retries=retries, session=session,
                                     reporter=RichReporter(console))
    took = time.perf_counter() - t0
    records = json.loads(Path(manifest).read_text())["files"]
    got = [r for r in records if r.get("status") == "downloaded"]
    fetched = sum(int(r["size"]) for r in got)
    reused = sum(r.get("status") == "skipped_verified" for r in records)
    console.print(f"[green]✓ Done[/green] in {took:.0f} s: {len(got)} downloaded ({size(fetched)}"
                  + (f", {size(fetched / took)}/s" if got and took > 0 else "") + f"), {reused} already present.")
    console.print(f"[dim]Manifest: {manifest}[/dim]")
    return manifest


# ---------------------------------------------------------------- entry point

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_cli()
    if not argv:
        if not (sys.stdin.isatty() and console.is_terminal):
            parser.print_help()      # scripts and pipes get the help, never a menu waiting for input
            return 0
        argv = ["interactive"]
    if argv[0] not in COMMANDS and argv[0] not in ("-h", "--help"):
        argv.insert(0, "download")   # the interface before subcommands: options only
    args = parser.parse_args(argv)
    try:
        if args.command == "interactive":
            from ar_analysis.figshare.browser import run as browse
            code = browse(args)
        elif args.command == "check":
            code = cmd_check(args)
        elif args.command == "list":
            code = cmd_list(args)
        else:
            run(args); code = 0
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted.[/yellow] Partial files are kept (.part); running the same command "
                      "again resumes them.")
        code = 130
    except (ValueError, OSError, requests.RequestException) as exc:
        console.print(f"[red]✗ {type(exc).__name__ if not isinstance(exc, ValueError) else 'Error'}:[/red] "
                      f"{_hint_on_error(exc)}")
        code = 1
    sys.exit(code) if code else None
    return code


if __name__ == "__main__":
    main()
