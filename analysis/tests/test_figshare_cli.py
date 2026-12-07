"""The download CLI: commands, older spellings, local comparison and progress accounting. No network."""
import hashlib
from unittest.mock import patch

import pytest
import requests

from ar_analysis.figshare import cli
from ar_analysis.figshare import download as d


def file(name, content=b'abcdefgh', ident=1):
    return dict(id=ident, name=name, size=len(content), supplied_md5=hashlib.md5(content).hexdigest(),
                computed_md5='', download_url=f'https://ndownloader.figshare.com/files/{ident}')


@pytest.fixture
def article():
    names = ['dataset_description.json', 'participants.tsv', 'sub-01/sub-01_sessions.tsv']
    for ses in ('01', '02'):
        stem = f'sub-01/ses-{ses}'
        names += [f'{stem}/beh/sub-01_ses-{ses}_task-AbsPattComp_beh.tsv',
                  f'{stem}/eeg/sub-01_ses-{ses}_task-AbsPattComp_eeg.bdf',
                  f'{stem}/eeg/sub-01_ses-{ses}_task-AbsPattComp_recording-eye1_physio.tsv.gz']
    return {'id': 1, 'title': 'test', 'version': 5, 'doi': 'x',
            'files': [file(n, ident=i + 1) for i, n in enumerate(names)]}


def test_options_without_a_command_still_mean_download(article, tmp_path):
    with patch.object(cli, 'run') as run:
        cli.main(['--subject', '1', '--dry-run', '--output', str(tmp_path)])
    assert run.call_args.args[0].command == 'download'
    with patch.object(cli, 'run') as run:   # older spellings stay accepted
        cli.main(['--download-subject', '1', '--download-session', '2', '--include-glob', '*.tsv', '--list'])
    args = run.call_args.args[0]
    assert args.subjects == ['1'] and args.sessions == ['2'] and args.include == ['*.tsv'] and args.dry_run


def test_no_arguments_prints_help_and_downloads_nothing(capsys):
    with patch.object(cli, 'run', side_effect=AssertionError('must not download')):
        assert cli.main([]) == 0


def test_check_reports_unreachable_figshare(capsys):
    with patch.object(d, 'public_article', side_effect=requests.ConnectionError('offline')):
        with pytest.raises(SystemExit) as exit_:
            cli.main(['check'])
    assert exit_.value.code == 1


def test_local_state_compares_size_and_partial(article, tmp_path):
    a, b, c, e = article['files'][3:7]
    for f, data in ((a, b'abcdefgh'), (b, b'short')):
        path = tmp_path / f['name']; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
    part = tmp_path / (c['name'] + '.part'); part.parent.mkdir(parents=True, exist_ok=True); part.write_bytes(b'abc')
    assert [cli._local_state(tmp_path, f) for f in (a, b, c, e)] == ['present', 'differs', 'partial', 'missing']
    (tmp_path / a['name']).write_bytes(b'abcdefgX')        # same size, other bytes: only --verify sees it
    assert cli._local_state(tmp_path, a) == 'present' and cli._local_state(tmp_path, a, verify=True) == 'differs'


def test_list_summary_groups_by_participant_and_session(article, capsys):
    with patch.object(d, 'public_article', return_value=article):
        cli.main(['list', '--subject', '1'])
    out = capsys.readouterr().out
    assert 'sub-01' in out and 'ses-01' in out and 'ses-02' in out and 'sessions.tsv' not in out


def test_unknown_participant_exits_with_a_hint(article, capsys):
    with patch.object(d, 'public_article', return_value=article), pytest.raises(SystemExit):
        cli.main(['list', '--subject', '9'])
    assert 'list' in capsys.readouterr().out


def test_reporter_counts_only_bytes_still_to_fetch():
    rep = cli.RichReporter(cli.Console(file=open('/dev/null', 'w')))   # not a terminal: plain lines
    big, small = file('a', b'x' * 100), file('b', b'y' * 20, 2)
    rep.begin([big, small], 120)
    rep.file_done(big, 'skipped_verified')
    rep.file_start(small, 0); rep.file_bytes(small, 20); rep.file_done(small, 'downloaded')
    assert rep.total == 20 and rep.done == 20 and rep.i == 2


def test_download_reports_progress_and_skips_confirmation_without_a_terminal(article, tmp_path):
    seen = []

    class Recorder(cli.RichReporter):
        def file_done(self, file, status):
            seen.append((file['name'], status)); super().file_done(file, status)

    class Session:
        def __enter__(self): return self
        def __exit__(self, *a): pass

        def get(self, url, **kw):
            class R:
                status_code = 200; headers = {}
                def __enter__(s): return s
                def __exit__(s, *a): pass
                def close(s): pass
                def raise_for_status(s): pass
                def iter_content(s, **k): yield b'abcdefgh'
            return R()

    args = cli.build_cli().parse_args(['download', '--subject', '1', '--session', '1', '--data-type', 'beh',
                                       '--output', str(tmp_path / 'out')])
    with patch.object(d, 'public_article', return_value=article), patch.object(cli, 'RichReporter', Recorder), \
            patch.object(cli.requests, 'Session', Session):
        cli.run(args)
    assert ('sub-01/ses-01/beh/sub-01_ses-01_task-AbsPattComp_beh.tsv', 'downloaded') in seen
    assert (tmp_path / 'out/sub-01/ses-01/beh/sub-01_ses-01_task-AbsPattComp_beh.tsv').read_bytes() == b'abcdefgh'


# ---------------------------------------------------------------- full-screen browser

import asyncio


def browse(article, tmp_path, keys, selected=()):
    """Run the browser headless, press keys, and return (app, its return value)."""
    from ar_analysis.figshare import browser

    async def go():
        app = browser.Browser(article, tmp_path / 'out', selected)
        async with app.run_test(size=(120, 40)) as pilot:
            for k in keys:
                await pilot.press(k)
            await pilot.pause()
            state = dict(rows=[r.path for r in app.rows], selected=set(app.selected),
                         current=app.current.path if app.current else None, screen=type(app.screen).__name__)
        return app, state
    return asyncio.run(go())


def test_browser_shows_the_tree_and_opens_folders(article, tmp_path):
    app, s = browse(article, tmp_path, ['right'])
    assert s['rows'][:2] == ['sub-01', 'sub-01/ses-01'] and 'sub-01/sub-01_sessions.tsv' in s['rows']
    app, s = browse(article, tmp_path, ['right', 'right', 'right', 'right', 'left', 'left'])
    assert s['current'] == 'sub-01/ses-01'                 # ← closes eeg/, then goes to its parent


def test_space_selects_a_folder_and_moves_down(article, tmp_path):
    app, s = browse(article, tmp_path, ['right', 'right', 'space'])          # into sub-01, select ses-01
    assert s['selected'] == {f['name'] for f in article['files'] if f['name'].startswith('sub-01/ses-01/')}
    assert s['current'] == 'sub-01/ses-02'
    app, s = browse(article, tmp_path, ['right', 'right', 'space', 'up', 'space'])   # again: unselects
    assert not s['selected']


def test_filter_type_and_select_all_only_take_what_is_shown(article, tmp_path):
    app, s = browse(article, tmp_path, ['slash', *'beh.tsv', 'enter', 'a'])
    assert s['selected'] == {f['name'] for f in article['files'] if f['name'].endswith('_beh.tsv')}
    app, s = browse(article, tmp_path, ['t', 'a'])                              # data type: EEG
    assert s['selected'] and all(f.endswith('.bdf') for f in s['selected'])
    app, s = browse(article, tmp_path, ['slash', 'q', 'escape'])                 # q types, Esc clears
    assert app.text == '' and s['screen'] == 'Screen'


def test_regex_filter_and_an_invalid_pattern_keeps_the_last_valid_one(article, tmp_path):
    want = {'sub-01/ses-02/beh/sub-01_ses-02_task-AbsPattComp_beh.tsv'}
    app, s = browse(article, tmp_path, ['slash', 'ctrl+r', *r'ses-0[2]/.*BEH\.tsv$', 'enter', 'a'])
    assert app.regex and s['selected'] == want                                  # case-insensitive
    app, s = browse(article, tmp_path, ['slash', 'ctrl+r', *r'ses-0[2]/.*beh\.tsv$(', 'enter', 'a'])
    assert app.rx_error and s['selected'] == want                               # status line did not crash
    app, s = browse(article, tmp_path, ['slash', *'ses-0[2]', 'enter', 'a'])     # text mode: a glob, not a regex
    assert not app.regex and not s['selected']


def test_escape_asks_before_quitting(article, tmp_path):
    app, s = browse(article, tmp_path, ['escape'])
    assert s['screen'] == 'Confirm'
    app, s = browse(article, tmp_path, ['escape', 'n'])
    assert s['screen'] == 'Screen' and app.return_value is None
    app, s = browse(article, tmp_path, ['escape', 'y'])
    assert app.return_value is None and not app.is_running


def test_download_returns_the_selection_after_confirmation(article, tmp_path):
    app, s = browse(article, tmp_path, ['slash', *'beh.tsv', 'enter', 'a', 'd', 'y'])
    assert sorted(f['name'] for f in app.return_value['files']) == sorted(
        f['name'] for f in article['files'] if f['name'].endswith('_beh.tsv'))
    assert app.return_value['output'] == tmp_path / 'out'
    app, s = browse(article, tmp_path, ['d'])                                    # nothing selected: no dialog
    assert s['screen'] == 'Screen' and app.is_running is False


def test_sort_by_size_puts_the_biggest_first(article, tmp_path):
    from ar_analysis.figshare import browser
    big = dict(article, files=[*article['files'], {**article['files'][0], 'id': 99, 'name': 'sub-02/x.tsv',
                                                    'size': 10 ** 9}])
    app, s = browse(big, tmp_path, ['s'])
    assert browser.SORTS[app.sort_i] == ('size', True) and s['rows'][0] == 'sub-02'


def test_no_arguments_without_a_terminal_never_opens_the_browser():
    with patch('ar_analysis.figshare.browser.run', side_effect=AssertionError('no browser in scripts')):
        assert cli.main([]) == 0


# ---------------------------------------------------------------- standalone script

def test_standalone_script_declares_every_library_the_downloader_imports():
    """`uv run download_dataset.py` installs only the script's own dependency block: it must cover the imports."""
    import ast
    import re
    import sys
    import tomllib
    from pathlib import Path

    analysis = Path(__file__).resolve().parents[1]
    script = (analysis / 'scripts/download_dataset.py').read_text()
    block = re.search(r'^# /// script$\n(.*?)^# ///$', script, re.S | re.M).group(1)
    meta = tomllib.loads(''.join(line[2:] + '\n' for line in block.splitlines()))
    declared = {re.split(r'[<>=!~\[ ]', d)[0].lower().replace('_', '-') for d in meta['dependencies']}

    imported = set()
    for name in ('download', 'cli', 'browser'):
        tree = ast.parse((analysis / f'src/ar_analysis/figshare/{name}.py').read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name.split('.')[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                imported.add(node.module.split('.')[0])
    third_party = {m.replace('_', '-') for m in imported
                   if m not in sys.stdlib_module_names and m not in ('__future__', 'ar_analysis')}
    assert third_party == declared
