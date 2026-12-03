"""Public, selective Figshare downloads with BIDS paths and verified resumption."""
from __future__ import annotations

from datetime import datetime, timezone
import fnmatch
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tempfile
import time
from typing import Any
from urllib.parse import urlparse
import uuid
import zipfile

import requests

DEFAULT_ARTICLE = 29573534
API_URL = 'https://api.figshare.com/v2'
ALIASES = {'eeg': 'eeg', 'beh': 'behavioral', 'behavior': 'behavioral',
           'behavioural': 'behavioral', 'behavioral': 'behavioral',
           'eye': 'eye-tracking', 'et': 'eye-tracking', 'eyetracking': 'eye-tracking',
           'eye-tracking': 'eye-tracking', 'eye_tracking': 'eye-tracking'}


class Reporter:
    """Progress hooks for downloads; the default does nothing (the CLI draws rich progress).

    Byte counts are absolute for the current file, so a restarted transfer simply
    reports a smaller number.
    """
    def begin(self, files, total_bytes): pass
    def file_start(self, file, received): pass
    def file_bytes(self, file, received): pass
    def file_verifying(self, file): pass
    def file_done(self, file, status): pass
    def retrying(self, file, attempt, error): pass
    def end(self): pass


def safe_name(name: str) -> PurePosixPath:
    if (not name or '\\' in name or '\x00' in name or ':' in name
            or any(part in ('', '.', '..') for part in name.split('/'))):
        raise ValueError(f'Unsafe remote filename: {name!r}')
    path = PurePosixPath(name)
    if path.is_absolute():
        raise ValueError(f'Unsafe remote filename: {name!r}')
    return path


def entity(prefix: str, value: str | int) -> str:
    value = str(value).strip().removeprefix(prefix + '-')
    if not re.fullmatch(r'[A-Za-z0-9]+', value):
        raise ValueError(f'Invalid {prefix} selector: {value!r}')
    return f'{prefix}-{int(value):02d}' if value.isdecimal() else f'{prefix}-{value}'


def entities(name: str) -> tuple[str | None, str | None]:
    parts = safe_name(name).parts
    return (next((p for p in parts[:-1] if p.startswith('sub-')), None),
            next((p for p in parts[:-1] if p.startswith('ses-')), None))


def modality(name: str) -> str | None:
    path = safe_name(name)
    # Eye recordings and eye event annotations live inside eeg/ in this dataset.
    if re.search(r'_recording-eye[^_]*_', path.name, re.IGNORECASE):
        return 'eye-tracking'
    if 'beh' in path.parts:
        return 'behavioral'
    if 'eeg' in path.parts:
        return 'eeg'
    return None


def shared_metadata(name: str) -> bool:
    path = safe_name(name)
    root_metadata = {'.bidsignore', 'dataset_description.json', 'participants.tsv',
                     'participants.json', 'README', 'README.md', 'README.txt',
                     'CHANGES', 'CHANGES.md', 'LICENSE', 'LICENSE.txt'}
    return ((len(path.parts) == 1 and path.name in root_metadata) or
            (modality(name) is None and bool(re.search(r'_(sessions|scans)\.(tsv|json)$', path.name))))


def matches(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, p) or fnmatch.fnmatchcase(PurePosixPath(name).name, p)
               for p in patterns)


def select_files(files: list[dict[str, Any]], *, subjects=(), sessions=(), data_types=(),
                 include=(), exclude=(), include_metadata=True, folder_path=None):
    """OR within a filter; AND between filters. Exclusions always win.

    Shared metadata is added only for subjects/sessions with matching data files.
    Include globs restrict data files; use include_metadata=False for an exact list.
    """
    subjects = {entity('sub', v) for v in subjects}
    sessions = {entity('ses', v) for v in sessions}
    try:
        types = {ALIASES[str(v).lower()] for v in data_types}
    except KeyError as exc:
        raise ValueError(f'Unknown data type: {exc.args[0]}') from exc
    if folder_path:
        folder_path = safe_name(folder_path.rstrip('/')).as_posix()
    seen = set()
    for file in files:
        name = safe_name(file['name']).as_posix()
        if name.casefold() in seen:
            raise ValueError(f'Duplicate remote path: {name}')
        seen.add(name.casefold())
    available = [entities(f['name']) for f in files]
    missing_subjects = subjects - {s for s, _ in available}
    missing_sessions = sessions - {t for s, t in available if not subjects or s in subjects}
    if missing_subjects or missing_sessions:
        raise ValueError(f'Unknown or unavailable selection: subjects={sorted(missing_subjects)}, sessions={sorted(missing_sessions)}')
    selected = []
    for file in files:
        name = file['name']; subject, session = entities(name)
        if subjects and subject not in subjects: continue
        if sessions and session not in sessions: continue
        if folder_path and name != folder_path and not name.startswith(folder_path + '/'): continue
        if types and modality(name) not in types: continue
        if include and not matches(name, include): continue
        if exclude and matches(name, exclude): continue
        selected.append(file)
    if not selected:
        raise ValueError('No files match these filters. Use --list with broader filters to inspect available paths.')
    if include_metadata:
        subject_set = {entities(f['name'])[0] for f in selected} - {None}
        session_set = {entities(f['name']) for f in selected}
        chosen = {f['name'] for f in selected}
        for file in files:
            name = file['name']; subject, session = entities(name)
            in_scope = (subject is None or (subject in subject_set and
                        (session is None or (subject, session) in session_set)))
            if shared_metadata(name) and in_scope and name not in chosen and not matches(name, exclude):
                selected.append(file)
    return sorted(selected, key=lambda f: f['name'])


def _request(session, url, *, retries=3, **kwargs):
    for attempt in range(retries):
        try:
            response = session.get(url, timeout=60, **kwargs)
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            response = getattr(exc, 'response', None)
            status = response.status_code if response is not None else None
            if response is not None: response.close()
            if attempt + 1 == retries or (status is not None and status < 500 and status not in (408, 429)):
                raise
            time.sleep(min(2 ** attempt, 30))
    raise AssertionError('retries must be positive')


def public_article(article_id=DEFAULT_ARTICLE, *, version=None, session=None, retries=3):
    if article_id < 1 or (version is not None and version < 1) or retries < 1:
        raise ValueError('Article ID, version and retries must be positive.')
    session = session or requests.Session()
    endpoint = f'{API_URL}/articles/{article_id}'
    if version is not None: endpoint += f'/versions/{version}'
    with _request(session, endpoint, retries=retries) as response:
        article = response.json()
    if not isinstance(article.get('files'), list):
        raise ValueError('The public article response has no file list.')
    return article


def _digest(path):
    md5 = hashlib.md5(); sha256 = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            md5.update(chunk); sha256.update(chunk)
    return {'md5': md5.hexdigest(), 'sha256': sha256.hexdigest()}


def _expected_md5(file):
    checksum = file.get('computed_md5') or file.get('supplied_md5')
    return checksum.lower() if checksum else None


def _verified(path, file):
    if path.stat().st_size != int(file['size']): return None
    hashes = _digest(path)
    if _expected_md5(file) and hashes['md5'] != _expected_md5(file): return None
    return hashes


def destination(root, name):
    root = Path(root).resolve()
    path = root.joinpath(*safe_name(name).parts)
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError(f'Destination escapes output root or is a symlink: {name}')
    return path


def download_file(file, target, *, session, overwrite=False, retries=3, reporter=None):
    """Resume a .part file; never expose unverified bytes at the final path."""
    reporter = reporter or Reporter()
    target = Path(target)
    if target.exists() and not overwrite:
        reporter.file_verifying(file)
        hashes = _verified(target, file)
        if hashes is None:
            raise FileExistsError(f'Existing file differs from Figshare: {target}. Use --overwrite to replace it.')
        return {'status': 'skipped_verified', **hashes}
    url = file.get('download_url', '')
    if file.get('is_link_only') or urlparse(url).scheme != 'https':
        raise ValueError(f'No supported HTTPS file download for {file["name"]}')
    expected = int(file['size'])
    if expected < 0: raise ValueError('Invalid remote file size')
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + '.part')
    if partial.is_symlink(): raise ValueError(f'Partial file is a symlink: {partial}')
    for attempt in range(retries):
        offset = partial.stat().st_size if partial.exists() else 0
        if partial.exists() and offset >= expected:
            reporter.file_verifying(file)
            hashes = _verified(partial, file)
            if hashes:
                partial.replace(target)
                return {'status': 'downloaded', **hashes}
            partial.unlink(); offset = 0
        headers = {'Accept-Encoding': 'identity'}
        if offset: headers['Range'] = f'bytes={offset}-'
        try:
            # Transfer retries include interrupted response bodies, not just HTTP setup.
            with _request(session, url, retries=1, stream=True, headers=headers) as response:
                if response.status_code == 206:
                    match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.headers.get('Content-Range', ''))
                    if not match or int(match[1]) != offset or int(match[3]) != expected:
                        raise ValueError(f'Invalid Content-Range for {file["name"]}')
                elif response.status_code == 200:
                    offset = 0  # Server ignored Range: start this partial file over.
                else:
                    raise ValueError(f'Unexpected download response {response.status_code}')
                reporter.file_start(file, offset)
                with partial.open('ab' if offset else 'wb') as stream:
                    received = offset
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if not chunk: continue
                        received += len(chunk)
                        if received > expected:
                            raise ValueError(f'Response exceeds expected size for {file["name"]}')
                        stream.write(chunk); reporter.file_bytes(file, received)
            reporter.file_verifying(file)
            hashes = _verified(partial, file)
            if hashes is None:
                raise ValueError(f'Size or MD5 verification failed for {file["name"]}; partial file retained for retry.')
            partial.replace(target)
            return {'status': 'downloaded', **hashes}
        except (requests.RequestException, ValueError) as exc:
            if attempt + 1 == retries: raise
            reporter.retrying(file, attempt + 1, exc)
            time.sleep(min(2 ** attempt, 30))
    raise ValueError('retries must be positive')


def _write_manifest(path, data):
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(data, indent=2) + '\n')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def download_selection(article, files, output, *, selection=None, archive=False,
                       overwrite=False, retries=3, session=None, reporter=None):
    if retries < 1: raise ValueError('retries must be positive')
    output = Path(output).expanduser().resolve()
    if archive and output.exists() and not overwrite:
        raise FileExistsError(f'Archive exists: {output}. Use --overwrite or a new output.')
    # Validate every destination before starting network transfers.
    for file in files: destination(output.parent if archive else output, file['name'])
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest_path = output.with_name(output.name + '.download.json')
    manifest = {
        'schema_version': 1, 'article_id': article['id'], 'version': article.get('version'),
        'doi': article.get('doi'), 'source': article.get('url_public_html'),
        'started_at_utc': datetime.now(timezone.utc).isoformat(),
        'output': str(output), 'format': 'zip' if archive else 'directory',
        'selection': selection or {}, 'status': 'running',
        'files': [{'id': f['id'], 'name': f['name'], 'size': f['size'],
                   'expected_md5': _expected_md5(f), 'status': 'pending'} for f in files],
    }
    session = session or requests.Session()
    reporter = reporter or Reporter()
    _write_manifest(manifest_path, manifest)
    zip_partial = output.with_name(output.name + '.part')
    original_error = None
    try:
        reporter.begin(files, sum(int(f['size']) for f in files))
        if archive:
            if zip_partial.is_symlink(): raise ValueError('Archive partial file is a symlink')
            with tempfile.TemporaryDirectory(prefix='figshare-', dir=output.parent) as temp:
                with zipfile.ZipFile(zip_partial, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as bundle:
                    for file, record in zip(files, manifest['files']):
                        temp_file = Path(temp) / str(file['id'])
                        record.update(download_file(file, temp_file, session=session, retries=retries,
                                                    reporter=reporter))
                        reporter.file_done(file, record['status'])
                        bundle.write(temp_file, arcname=file['name'])
                        temp_file.unlink()
                        _write_manifest(manifest_path, manifest)
            zip_partial.replace(output)
        else:
            output.mkdir(parents=True, exist_ok=True)
            for file, record in zip(files, manifest['files']):
                record.update(download_file(file, destination(output, file['name']), session=session,
                                            overwrite=overwrite, retries=retries, reporter=reporter))
                reporter.file_done(file, record['status'])
                _write_manifest(manifest_path, manifest)
        manifest['status'] = 'completed'
    except BaseException as exc:
        original_error = exc
        manifest['status'] = 'failed'
        manifest['error'] = f'{type(exc).__name__}: {exc}'
        raise
    finally:
        reporter.end()
        manifest['finished_at_utc'] = datetime.now(timezone.utc).isoformat()
        try:
            _write_manifest(manifest_path, manifest)
        except Exception as metadata_error:
            if original_error is None:
                raise
            original_error.add_note(f'Could not finalize download manifest: {metadata_error}')
    return manifest_path


# The command-line interface (rich progress, check / list / download) lives in cli.py;
# these names stay here for existing callers (figshare_api.py, scripts, tests).

def build_arg_parser():
    from ar_analysis.figshare.cli import build_arg_parser
    return build_arg_parser()


def run(args):
    from ar_analysis.figshare.cli import run
    return run(args)


def main(argv=None):
    from ar_analysis.figshare.cli import main
    return main(argv)


if __name__ == '__main__':
    main()
