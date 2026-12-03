"""Selection and fault-injection tests; no network or credentials required."""
import argparse
import hashlib
import json
from pathlib import Path
from unittest.mock import patch
import zipfile

import pytest
import requests

from ar_analysis.figshare import download as d


def file(name, content=b'abcdefgh', ident=1):
    return dict(id=ident, name=name, size=len(content), supplied_md5=hashlib.md5(content).hexdigest(),
                computed_md5='', download_url=f'https://ndownloader.figshare.com/files/{ident}')


@pytest.fixture
def files():
    names = ['dataset_description.json', 'participants.tsv', 'participants.json', 'README.md']
    for sub in ['01', '02', '10']:
        names += [f'sub-{sub}/sub-{sub}_sessions.tsv', f'sub-{sub}/sub-{sub}_sessions.json']
        for ses in ['01', '02']:
            folder = f'sub-{sub}/ses-{ses}'
            stem = f'sub-{sub}_ses-{ses}_task-AbsPattComp'
            names += [f'{folder}/{stem}_scans.tsv',
                      f'{folder}/beh/{stem}_beh.tsv', f'{folder}/beh/{stem}_beh.json']
            names += [f'{folder}/eeg/{stem}_{suffix}' for suffix in (
                'eeg.bdf', 'eeg.json', 'channels.tsv', 'events.tsv', 'events.json',
                'recording-eye1_physio.tsv.gz', 'recording-eye1_physio.json',
                'recording-eye1_physioevents.tsv.gz', 'recording-eye1_physioevents.json')]
    return [file(name, ident=i+1) for i, name in enumerate(names)]


def test_select_subject_session_and_modality_with_scoped_metadata(files):
    selected = d.select_files(files, subjects=[1], sessions=['ses-02'], data_types=['eeg'])
    names = [f['name'] for f in selected]
    assert len(names) == 12
    assert 'participants.tsv' in names
    assert 'sub-01/sub-01_sessions.tsv' in names
    assert all('sub-02/' not in n and 'sub-10/' not in n and '/ses-01/' not in n for n in names)
    assert not any('recording-eye' in n or '/beh/' in n for n in names)


@pytest.mark.parametrize('alias', ['et', 'eye-tracking', 'eye', 'eyetracking'])
def test_eye_files_are_not_confused_with_eeg(files, alias):
    selected = d.select_files(files, subjects=['sub-01'], sessions=[1], data_types=[alias], include_metadata=False)
    assert len(selected) == 4
    assert all('recording-eye1' in f['name'] for f in selected)


def test_multiple_filters_union_within_intersection_between_and_exclude_wins(files):
    selected = d.select_files(files, subjects=[1, 2], sessions=[1], data_types=['eeg', 'beh'],
                              include=['*_beh.tsv', '*_eeg.json'], exclude=['sub-02/*'], include_metadata=False)
    assert len(selected) == 2
    assert all(f['name'].startswith('sub-01/ses-01/') for f in selected)
    assert d.select_files(files, include=['participants.tsv'], include_metadata=False)[0]['name'] == 'participants.tsv'


def test_session_alone_and_folder_filter(files):
    selected = d.select_files(files, sessions=[2], data_types=['behavioral'], include_metadata=False)
    assert len(selected) == 6
    assert all('/ses-02/' in f['name'] for f in selected)
    selected = d.select_files(files, folder_path='sub-01/ses-01/beh', include_metadata=False)
    assert len(selected) == 2


@pytest.mark.parametrize('filters', [{'subjects': [99]}, {'sessions': [99]},
    {'data_types': ['audio']}, {'include': ['nothing*']}, {'subjects': ['../bad']}])
def test_invalid_or_empty_selection_does_not_fall_back_to_all(files, filters):
    with pytest.raises(ValueError): d.select_files(files, **filters)


@pytest.mark.parametrize('name', ['../escape', '/absolute', 'a/../b', 'a\\b', 'a//b', 'C:/bad'])
def test_unsafe_remote_names_are_rejected(name):
    with pytest.raises(ValueError): d.select_files([file(name)])


def test_duplicate_names_and_symlink_escape_are_rejected(tmp_path):
    with pytest.raises(ValueError): d.select_files([file('a'), file('A', ident=2)])
    outside = tmp_path / 'outside'; outside.mkdir()
    root = tmp_path / 'root'; root.mkdir(); (root / 'sub-01').symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError): d.destination(root, 'sub-01/file')


class Response:
    def __init__(self, chunks=(), status=200, headers=None, payload=None):
        self.chunks=chunks; self.status_code=status; self.headers=headers or {}; self.payload=payload
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def close(self): pass
    def json(self): return self.payload
    def raise_for_status(self):
        if self.status_code >= 400: raise requests.HTTPError(str(self.status_code), response=self)
    def iter_content(self, **kwargs):
        for chunk in self.chunks:
            if isinstance(chunk, Exception): raise chunk
            yield chunk


class Session:
    def __init__(self, responses): self.responses=iter(responses); self.calls=[]
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs)); return next(self.responses)


def test_public_version_fetch_uses_no_account_endpoint():
    session=Session([Response(payload={'id': 29573534, 'version': 5, 'files': []})])
    assert d.public_article(version=5, session=session)['version'] == 5
    assert session.calls[0][0].endswith('/articles/29573534/versions/5')
    assert 'headers' not in session.calls[0][1]


def test_transfer_verifies_checksums_and_skips_existing_verified_file(tmp_path):
    target=tmp_path/'out'; remote=file('out'); session=Session([Response([b'abc', b'defgh'])])
    first=d.download_file(remote,target,session=session)
    second=d.download_file(remote,target,session=session)
    assert first['status']=='downloaded' and second['status']=='skipped_verified'
    assert first['sha256']==hashlib.sha256(target.read_bytes()).hexdigest()
    assert len(session.calls)==1
    assert not (tmp_path/'out.part').exists()


def test_interrupted_stream_resumes_at_exact_offset(tmp_path):
    target=tmp_path/'out'
    session=Session([Response([b'abc',requests.ConnectionError('interrupted')]),
                     Response([b'defgh'],206,{'Content-Range':'bytes 3-7/8'})])
    with patch.object(d.time,'sleep'):
        d.download_file(file('out'),target,session=session,retries=2)
    assert session.calls[1][1]['headers']['Range']=='bytes=3-'
    assert target.read_bytes()==b'abcdefgh'


def test_existing_partial_and_server_ignoring_range_restart_safely(tmp_path):
    (tmp_path/'out.part').write_bytes(b'abc')
    session=Session([Response([b'abcdefgh'])])
    d.download_file(file('out'),tmp_path/'out',session=session)
    assert session.calls[0][1]['headers']['Range']=='bytes=3-'
    assert (tmp_path/'out').read_bytes()==b'abcdefgh'


def test_corrupt_download_does_not_replace_existing_file(tmp_path):
    target=tmp_path/'out'; target.write_bytes(b'previous')
    with pytest.raises(FileExistsError): d.download_file(file('out'),target,session=Session([]))
    with pytest.raises(ValueError,match='verification'):
        d.download_file(file('out'),target,session=Session([Response([b'corrupt!'])]),overwrite=True,retries=1)
    assert target.read_bytes()==b'previous'


def test_invalid_range_does_not_append_or_publish(tmp_path):
    (tmp_path/'out.part').write_bytes(b'abc')
    with pytest.raises(ValueError,match='Content-Range'):
        d.download_file(file('out'),tmp_path/'out',session=Session([
            Response([b'defgh'],206,{'Content-Range':'bytes 2-7/8'})]),retries=1)
    assert not (tmp_path/'out').exists()
    assert (tmp_path/'out.part').read_bytes()==b'abc'


def test_manifest_and_zip_preserve_paths_and_failed_zip_preserves_previous(tmp_path):
    article={'id':29573534,'version':5}; remote=file('sub-01/ses-01/beh/data.tsv')
    output=tmp_path/'selected.zip'
    manifest=d.download_selection(article,[remote],output,archive=True,session=Session([Response([b'abcdefgh'])]))
    data=json.loads(manifest.read_text()); assert data['status']=='completed' and data['version']==5
    with zipfile.ZipFile(output) as z: assert z.read(remote['name'])==b'abcdefgh'
    original=output.read_bytes()
    with pytest.raises(ValueError):
        d.download_selection(article,[remote],output,archive=True,overwrite=True,retries=1,
                             session=Session([Response([b'bad'])]))
    assert output.read_bytes()==original
    assert json.loads(manifest.read_text())['status']=='failed'


def test_directory_manifest_is_outside_bids_tree(tmp_path):
    root=tmp_path/'raw-BIDS'; remote=file('sub-01/a.tsv')
    manifest=d.download_selection({'id':1},[remote],root,session=Session([Response([b'abcdefgh'])]))
    assert manifest.parent==root.parent
    assert (root/remote['name']).read_bytes()==b'abcdefgh'
    assert json.loads(manifest.read_text())['files'][0]['expected_md5']==remote['supplied_md5']


def test_legacy_download_routes_to_public_helper_without_loading_token(tmp_path):
    from ar_analysis.figshare import api
    with patch.object(api,'load_token',side_effect=AssertionError('must not read secrets')), patch.object(d,'run') as run:
        api.main(['--download-subject','1','--download-session','2','--data-type','et','--dry-run','--output',str(tmp_path/'subset.zip')])
    args=run.call_args.args[0]
    assert args.subjects==['1'] and args.sessions==['2'] and args.data_types==['et']
    assert args.format=='zip' and args.dry_run
    with pytest.raises(SystemExit): api.main(['--download','--publish'])


def test_complete_partial_is_verified_without_network(tmp_path):
    (tmp_path/'out.part').write_bytes(b'abcdefgh')
    result=d.download_file(file('out'),tmp_path/'out',session=Session([]))
    assert result['status']=='downloaded'
    assert (tmp_path/'out').read_bytes()==b'abcdefgh'


def test_unrelated_root_data_is_not_added_as_metadata(files):
    files.append(file('unrelated_big_archive.zip', ident=999))
    selected=d.select_files(files,subjects=[1],sessions=[1],data_types=['beh'])
    assert all(f['name'] != 'unrelated_big_archive.zip' for f in selected)


def test_admin_listing_still_uses_authenticated_client():
    from ar_analysis.figshare import api
    with patch.object(api, 'load_token', return_value='test-token') as token, patch.object(api, 'FigshareClient') as client:
        client.return_value.get_article.return_value={'id':29573534,'title':'test'}
        client.return_value.list_files.return_value=[]
        api.main(['--list'])
    token.assert_called_once()
    client.assert_called_once_with(token='test-token')
    client.return_value.list_files.assert_called_once_with(29573534)


def test_dry_run_only_reads_public_manifest_and_does_not_create_destination(files, tmp_path):
    args=d.build_arg_parser().parse_args(['--subject','1','--session','1','--data-type','beh',
                                         '--dry-run','--output',str(tmp_path/'new')])
    with patch.object(d, 'public_article', return_value={'id':1,'title':'test','version':5,'files':files}), patch.object(d, 'download_selection', side_effect=AssertionError('must not transfer')):
        d.run(args)
    assert not (tmp_path/'new').exists()
