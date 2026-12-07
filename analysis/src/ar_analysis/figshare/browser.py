"""Full-screen browser for the public dataset: the whole folder tree, with selection, filter, sort and download.

Opened by ``download_dataset.py`` with no arguments in a terminal (or ``download_dataset.py interactive``).

    ↑ ↓ PgUp PgDn Home End  move          → / l  open a folder     ← / h  close it, or go to the parent
    space                   (un)select and move down; on a folder, everything shown in it
    a / u / i               select all / unselect all / invert (what the filter shows)
    /                       filter by text or glob      t  data type      s  sort      e / c  open / close all
    o                       destination folder          d  download       ?  help      Esc / q  quit (asks first)

The app returns what to download; the caller downloads it with progress in the plain terminal.
"""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path, PurePosixPath

from rich.filesize import decimal as size
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, Static

from ar_analysis.figshare import cli
from ar_analysis.figshare import download as dl

TYPE_FILTERS = [None, "eeg", "eye-tracking", "behavioral", "metadata"]
TYPE_NAME = {None: "all", "eeg": "EEG", "eye-tracking": "eye tracking", "behavioral": "behaviour", "metadata": "metadata"}
SORTS = [("name", False), ("size", True), ("size", False), ("type", False)]
SORT_NAME = {("name", False): "name", ("size", True): "size ↓", ("size", False): "size ↑", ("type", False): "type"}
MARK = {"all": Text("☑", style="bold green"), "some": Text("◩", style="bold yellow"), "none": Text("☐", style="dim")}
LOCAL = {"present": Text("✓", style="green"), "partial": Text("partial", style="cyan"),
         "differs": Text("≠ differs", style="red"), "missing": Text("")}


class Node:
    __slots__ = ("name", "path", "file", "children", "parent", "depth")

    def __init__(self, name, path, parent=None, file=None):
        self.name, self.path, self.parent, self.file = name, path, parent, file
        self.children: list[Node] = []
        self.depth = parent.depth + 1 if parent else -1

    @property
    def is_dir(self):
        return self.file is None

    def files(self):
        if self.file is not None:
            yield self
        for c in self.children:
            yield from c.files()


def build_tree(files) -> tuple[Node, dict[str, Node]]:
    root = Node("", "")
    index = {"": root}
    for f in files:
        parts = PurePosixPath(f["name"]).parts
        node = root
        for i, part in enumerate(parts[:-1]):
            path = "/".join(parts[: i + 1])
            if path not in index:
                index[path] = Node(part, path, node); node.children.append(index[path])
            node = index[path]
        leaf = Node(parts[-1], f["name"], node, f); node.children.append(leaf); index[f["name"]] = leaf
    return root, index


def kind(node):
    return dl.modality(node.path) or "metadata"


# ---------------------------------------------------------------- dialogs

class Confirm(ModalScreen[bool]):
    BINDINGS = [Binding("y,enter", "answer(True)", "Yes"), Binding("n,escape", "answer(False)", "No")]
    DEFAULT_CSS = """
    Confirm { align: center middle; }
    #box { width: 72; height: auto; border: thick $accent; background: $surface; padding: 1 2; }
    #box Horizontal { height: auto; margin-top: 1; align-horizontal: right; }
    #box Button { margin-left: 2; }
    """

    def __init__(self, message, yes="Yes", no="No"):
        super().__init__()
        self.message, self.yes, self.no = message, yes, no

    def compose(self) -> ComposeResult:
        with Vertical(id="box"):
            yield Static(self.message)
            with Horizontal():
                yield Button(f"{self.no} (n)", id="no")
                yield Button(f"{self.yes} (y)", id="yes", variant="primary")

    def on_mount(self):
        self.query_one("#yes").focus()

    def action_answer(self, value):
        self.dismiss(value)

    def on_button_pressed(self, event):
        self.dismiss(event.button.id == "yes")


class AskFolder(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    AskFolder { align: center middle; }
    #box { width: 90; height: auto; border: thick $accent; background: $surface; padding: 1 2; }
    """

    def __init__(self, current):
        super().__init__()
        self.current = current

    def compose(self) -> ComposeResult:
        with Vertical(id="box"):
            yield Label("Download to folder (Enter to confirm, Esc to cancel):")
            yield Input(value=str(self.current), id="folder")

    def on_input_submitted(self, event):
        self.dismiss(event.value.strip() or None)

    def action_cancel(self):
        self.dismiss(None)


HELP = """\
[b]Move[/b]        ↑ ↓  PgUp PgDn  Home End
[b]Folders[/b]     → or l opens a folder (again: goes into it) · ← or h closes it, or goes to the parent
            Enter opens or closes · e opens all · c closes all
[b]Select[/b]      space (un)selects the row and moves down; on a folder, all files it shows
            a selects all · u unselects all · i inverts  (all: what the filter shows)
[b]Filter[/b]      / types a filter: text anywhere in the path, or a glob like *_events.tsv
            Ctrl+R switches to a regular expression, searched in the path, ignoring case,
            e.g. ses-0[12]/.*_(events|beh)\\.tsv$ or ^sub-(0[1-5])/
            (Enter keeps it, Esc clears it) · t cycles the data type: all, EEG, eye tracking,
            behaviour, metadata
[b]Sort[/b]        s cycles name, size ↓, size ↑, type (or click a column title)
[b]Download[/b]    o sets the destination folder · d downloads the selection
            The Local column shows what's already in that folder: ✓ present, partial
            (resumes), ≠ differs. Files already present are checked, not downloaded again.
[b]Quit[/b]        Esc or q (asks first)

Press any key to close this help."""


class Help(ModalScreen):
    DEFAULT_CSS = """
    Help { align: center middle; }
    #box { width: 100; height: auto; border: thick $accent; background: $surface; padding: 1 2; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="box"):
            yield Static(HELP)

    def on_key(self, event):
        event.stop(); self.dismiss()


# ---------------------------------------------------------------- the tree table

class FilterInput(Input):
    def on_key(self, event):
        if event.key == "escape":       # Esc in the filter clears it, rather than quitting
            event.stop(); self.value = ""; self.app.query_one(TreeTable).focus()
        elif event.key in ("down", "up"):
            event.stop(); self.app.query_one(TreeTable).focus()


class TreeTable(DataTable):
    BINDINGS = [
        Binding("space", "toggle", "Select", show=True),
        Binding("right,l", "open", "Open", show=False),
        Binding("left,h", "close", "Close", show=False),
        Binding("enter", "flip", "Open/close", show=False),
    ]

    def action_toggle(self): self.app.toggle_current()
    def action_open(self): self.app.open_current()
    def action_close(self): self.app.close_current()
    def action_flip(self): self.app.flip_current()


class Browser(App):
    TITLE = "Abstract reasoning dataset"
    CSS = """
    #bar { height: 3; padding: 0 1; }
    #bar Input { width: 1fr; }
    #mode { width: auto; padding: 1 1 0 0; color: $text-muted; }
    #status { height: 2; padding: 0 1; background: $boost; }
    TreeTable { height: 1fr; }
    """
    PLACEHOLDER = {False: "/  filter: text in the path, or a glob such as *_events.tsv   (Ctrl+R: regex)",
                   True: r"/  regex, searched in the path, e.g. ses-0[12]/.*_(events|beh)\.tsv$   (Ctrl+R: text/glob)"}
    BINDINGS = [
        Binding("ctrl+r", "toggle_regex", "Regex", priority=True),
        Binding("slash", "filter", "Filter"),
        Binding("t", "type_filter", "Type"),
        Binding("s", "sort", "Sort"),
        Binding("a", "select_all", "All"),
        Binding("u", "unselect_all", "None"),
        Binding("i", "invert", "Invert", show=False),
        Binding("e", "expand_all", "Open all", show=False),
        Binding("c", "collapse_all", "Close all", show=False),
        Binding("o", "output", "Folder"),
        Binding("d", "download", "Download"),
        Binding("question_mark", "help", "Help"),
        Binding("escape,q", "quit_confirm", "Quit"),
    ]

    def __init__(self, article, output: Path, selected=(), version=None):
        super().__init__()
        self.article = article
        self.output = Path(output).expanduser()
        self.root, self.index = build_tree(article["files"])
        self.selected: set[str] = set(selected)
        self.expanded: set[str] = set()
        self.expanded_off: set[str] = set()        # folders closed by hand while a filter opens everything
        self.text = ""
        self.regex = False           # Ctrl+R: the filter is a regular expression
        self.rx = None               # the last regex that compiled; an invalid one keeps it
        self.rx_error = None
        self.type_i = 0
        self.sort_i = 0
        self.local: dict[str, str] = {}
        self.rows: list[Node] = []
        self.sub_title = f"version {article.get('version')} · {len(article['files'])} files, " \
                         f"{size(sum(int(f['size']) for f in article['files']))} · Figshare"

    # ------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="bar"):
            yield Static("text/glob", id="mode")
            yield FilterInput(placeholder=self.PLACEHOLDER[False], id="filter")
        yield TreeTable(cursor_type="row", zebra_stripes=True, id="tree")
        yield Static(id="status")
        yield Footer()

    def on_mount(self):
        t = self.query_one(TreeTable)
        for label, key, width in (("", "mark", 2), ("Name", "name", None), ("Type", "type", 13),
                                  ("Files", "files", 6), ("Size", "size", 10), ("Local", "local", 10)):
            t.add_column(label, key=key, width=width)
        self.scan_local()
        self.rebuild()
        t.focus()

    # ------------------------------------------------------------ model
    def matches(self, node):
        tf = TYPE_FILTERS[self.type_i]
        if tf and kind(node) != tf:
            return False
        if self.text:
            q = self.text
            if self.regex:
                return self.rx is None or bool(self.rx.search(node.path))
            if any(ch in q for ch in "*?["):
                return fnmatch.fnmatch(node.path, q) or fnmatch.fnmatch(node.name, q)
            return q.lower() in node.path.lower()
        return True

    @property
    def filtering(self):
        return bool(self.text) or TYPE_FILTERS[self.type_i] is not None

    def shown_files(self, node):
        return [f for f in node.files() if self.matches(f)]

    def sort_key(self, node):
        how, _ = SORTS[self.sort_i]
        if how == "size":
            return sum(int(f.file["size"]) for f in self.shown_files(node))
        if how == "type":
            return (kind(node) if not node.is_dir else "", cli._sorted_key(node.path + "/x"))
        return cli._sorted_key(node.path + ("/x" if node.is_dir else ""))

    def children(self, node):
        kids = [c for c in node.children if (self.matches(c) if not c.is_dir else self.shown_files(c))]
        _, rev = SORTS[self.sort_i]
        kids.sort(key=self.sort_key, reverse=rev)
        if SORTS[self.sort_i][0] == "name":
            kids.sort(key=lambda c: not c.is_dir)          # folders first, like a file manager
        return kids

    def is_open(self, node):
        return node.path in self.expanded or (self.filtering and node.path not in self.expanded_off)

    def flatten(self):
        out = []
        def walk(node):
            for c in self.children(node):
                out.append(c)
                if c.is_dir and self.is_open(c):
                    walk(c)
        walk(self.root)
        return out

    def state(self, node):
        files = self.shown_files(node) if node.is_dir else [node]
        n = sum(f.path in self.selected for f in files)
        return "none" if not n else "all" if n == len(files) else "some"

    def scan_local(self):
        root = self.output
        self.local = ({f["name"]: cli._local_state(root, f) for f in self.article["files"]}
                      if root.exists() else {})

    # ------------------------------------------------------------ drawing
    def cells(self, node):
        indent = "  " * node.depth
        if node.is_dir:
            files = self.shown_files(node)
            name = Text(f"{indent}{'▾' if self.is_open(node) else '▸'} {node.name}/", style="bold")
            have = sum(self.local.get(f.path) == "present" for f in files)
            local = (Text("✓ all", style="green") if files and have == len(files)
                     else Text(f"{have}/{len(files)}") if have else Text(""))
            return [MARK[self.state(node)], name, Text(""), Text(str(len(files)), justify="right"),
                    Text(size(sum(int(f.file["size"]) for f in files)), justify="right"), local]
        k = kind(node)
        return [MARK[self.state(node)], Text(f"{indent}  {node.name}"),
                Text(cli.TYPE_LABEL.get(k, "metadata"), style="dim"), Text(""),
                Text(size(int(node.file["size"])), justify="right"), LOCAL[self.local.get(node.path, "missing")]]

    def rebuild(self, keep=None):
        t = self.query_one(TreeTable)
        current = keep or (self.rows[t.cursor_row].path if self.rows and t.cursor_row < len(self.rows) else None)
        self.rows = self.flatten()
        t.clear()
        for node in self.rows:
            t.add_row(*self.cells(node), key=node.path or "/")
        paths = [n.path for n in self.rows]
        if current in paths:
            t.move_cursor(row=paths.index(current), animate=False)
        self.update_status()

    def redraw_rows(self, nodes=None):
        """Refresh the selection marks (and folder sums) without rebuilding the table."""
        t = self.query_one(TreeTable)
        for node in nodes if nodes is not None else self.rows:
            try:
                for col, cell in zip(("mark", "name", "type", "files", "size", "local"), self.cells(node)):
                    t.update_cell(node.path or "/", col, cell)
            except Exception:       # row not shown
                pass
        self.update_status()

    def update_status(self):
        chosen = [self.index[p].file for p in self.selected]
        total = sum(int(f["size"]) for f in chosen)
        todo = sum(int(f["size"]) for f in chosen if self.local.get(f["name"]) != "present")
        here = len(chosen) - sum(self.local.get(f["name"]) != "present" for f in chosen)
        # built as styled Text, not markup: filters such as ses-0[12] contain brackets
        t = Text.assemble(("Selected ", "bold"), f"{len(chosen)} files, {size(total)}")
        if self.local and chosen:
            t.append(" · "); t.append(size(todo), "bold"); t.append(f" to download, {here} already there")
        t.append("   │  ", "dim"); t.append("filter: ")
        parts = []
        if self.text:
            parts.append(Text.assemble(f"{'regex' if self.regex else 'text'} “{self.text}”",
                                       (f" (invalid: {self.rx_error}; showing the last valid one)", "red")
                                       if self.rx_error else ""))
        if TYPE_FILTERS[self.type_i]:
            parts.append(Text(TYPE_NAME[TYPE_FILTERS[self.type_i]]))
        t.append(Text(", ").join(parts) if parts else Text("none"))
        t.append("   │  ", "dim"); t.append(f"sort: {SORT_NAME[SORTS[self.sort_i]]}\n")
        t.append("Destination: ", "dim"); t.append(str(self.output))
        if not self.output.exists():
            t.append(" (doesn't exist yet)", "dim")
        self.query_one("#status", Static).update(t)

    # ------------------------------------------------------------ current row
    @property
    def current(self):
        t = self.query_one(TreeTable)
        return self.rows[t.cursor_row] if self.rows and 0 <= t.cursor_row < len(self.rows) else None

    def affected(self, node):
        """The rows whose marks can change when node's selection changes."""
        out, p = [], node
        while p is not None and p.path:
            out.append(p); p = p.parent
        if node.is_dir:
            out += [r for r in self.rows if r.path.startswith(node.path + "/")]
        return out

    def toggle_current(self):
        node = self.current
        if node is None:
            return
        files = {f.path for f in (self.shown_files(node) if node.is_dir else [node])}
        if files <= self.selected:
            self.selected -= files
        else:
            self.selected |= files
        self.redraw_rows(self.affected(node))
        self.query_one(TreeTable).action_cursor_down()

    def open_current(self):
        node = self.current
        if node is None or not node.is_dir:
            return
        if self.is_open(node):
            self.query_one(TreeTable).action_cursor_down()          # already open: go into it
        else:
            self.expanded.add(node.path); self.expanded_off.discard(node.path); self.rebuild(keep=node.path)

    def close_current(self):
        node = self.current
        if node is None:
            return
        if node.is_dir and self.is_open(node):
            self.expanded.discard(node.path); self.expanded_off.add(node.path); self.rebuild(keep=node.path)
        elif node.parent is not None and node.parent.path:
            self.rebuild(keep=node.parent.path)                       # go to the parent

    def flip_current(self):
        node = self.current
        if node is not None and node.is_dir:
            (self.close_current if self.is_open(node) else self.open_current)()

    # ------------------------------------------------------------ actions
    def action_filter(self):
        self.query_one("#filter", Input).focus()

    def on_input_changed(self, event):
        if event.input.id == "filter":
            self.text = event.value.strip()
            self.compile_regex()
            self.expanded_off.clear()
            self.rebuild()

    def compile_regex(self):
        """Case-insensitive, searched anywhere in the path; while a pattern doesn't compile, keep the last one."""
        self.rx_error = None
        if not (self.regex and self.text):
            self.rx = None
            return
        try:
            self.rx = re.compile(self.text, re.IGNORECASE)
        except re.error as exc:
            self.rx_error = str(exc)

    def action_toggle_regex(self):
        self.regex = not self.regex
        self.query_one("#mode", Static).update("[b]regex[/b]" if self.regex else "text/glob")
        self.query_one("#filter", Input).placeholder = self.PLACEHOLDER[self.regex]
        self.compile_regex()
        self.expanded_off.clear()
        self.rebuild()
        self.notify(f"Filter: {'regular expression' if self.regex else 'text or glob'}", timeout=1.5)

    def on_input_submitted(self, event):
        if event.input.id == "filter":
            self.query_one(TreeTable).focus()

    def action_type_filter(self):
        self.type_i = (self.type_i + 1) % len(TYPE_FILTERS)
        self.expanded_off.clear()
        self.rebuild()
        self.notify(f"Data type: {TYPE_NAME[TYPE_FILTERS[self.type_i]]}", timeout=1.5)

    def action_sort(self):
        self.sort_i = (self.sort_i + 1) % len(SORTS)
        self.rebuild()
        self.notify(f"Sorted by {SORT_NAME[SORTS[self.sort_i]]}", timeout=1.5)

    def on_data_table_header_selected(self, event):
        key = event.column_key.value
        order = {"name": 0, "size": 1 if SORTS[self.sort_i] != ("size", True) else 2, "type": 3}
        if key in order:
            self.sort_i = order[key]; self.rebuild()

    def _set_all(self, mode):
        shown = {f.path for f in self.shown_files(self.root)}
        if mode == "all": self.selected |= shown
        elif mode == "none": self.selected -= shown
        else: self.selected ^= shown
        self.redraw_rows()

    def action_select_all(self): self._set_all("all")
    def action_unselect_all(self): self._set_all("none")
    def action_invert(self): self._set_all("invert")

    def action_expand_all(self):
        self.expanded |= {p for p, n in self.index.items() if n.is_dir and p}; self.expanded_off.clear(); self.rebuild()

    def action_collapse_all(self):
        self.expanded.clear(); self.expanded_off |= {p for p, n in self.index.items() if n.is_dir and p}
        self.rebuild()

    def action_help(self):
        self.push_screen(Help())

    def action_output(self):
        def done(value):
            if value:
                self.output = Path(value).expanduser(); self.scan_local(); self.redraw_rows()
        self.push_screen(AskFolder(self.output), done)

    def action_download(self):
        if not self.selected:
            self.notify("Nothing selected: space selects a row, a selects everything shown.", severity="warning")
            return
        chosen = [self.index[p].file for p in sorted(self.selected)]
        todo = [f for f in chosen if self.local.get(f["name"]) != "present"]
        msg = (f"Download [b]{len(todo)}[/b] files ([b]{size(sum(int(f['size']) for f in todo))}[/b])"
               + (f", and check the {len(chosen) - len(todo)} already there," if len(todo) < len(chosen) else "")
               + f" to\n{self.output}?")
        self.push_screen(Confirm(msg, yes="Download", no="Not yet"),
                         lambda ok: ok and self.exit({"files": chosen, "output": self.output,
                                                      "selected": set(self.selected)}))

    def action_quit_confirm(self):
        n = len(self.selected)
        msg = "Quit without downloading?" + (f"\nThe selection of {n} files will be lost." if n else "")
        self.push_screen(Confirm(msg, yes="Quit", no="Stay"), lambda ok: ok and self.exit(None))


def run(args):
    """Open the browser; download what it returns with progress; offer to go back. Returns an exit code."""
    import requests
    from rich.prompt import Confirm as Ask

    console = cli.console
    with requests.Session() as session:
        try:
            article = cli._fetch(args, session)
        except requests.RequestException as exc:
            console.print(f"[red]✗ Figshare is not reachable:[/red] {exc}")
            return 1
        output, selected = Path(getattr(args, "output", None) or "raw-BIDS").expanduser(), set()
        while True:
            result = Browser(article, output, selected).run()
            if not result:
                console.print("[dim]Nothing downloaded.[/dim]")
                return 0
            output, selected = result["output"], result["selected"]
            try:
                cli.transfer(article, result["files"], output, filters={"files": sorted(selected)},
                             retries=args.retries, session=session)
                selected = set()            # done: start the next round with a clean selection
            except KeyboardInterrupt:
                console.print("\n[yellow]Stopped.[/yellow] Partial files are kept; downloading again resumes them.")
            except (ValueError, OSError, requests.RequestException) as exc:
                console.print(f"[red]✗ {exc}[/red]")
            if not Ask.ask("Back to the browser?", default=True, console=console):
                return 0
