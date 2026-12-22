"""Store event lists as inline JSON or an ordered index of bounded gzip parts."""

import hashlib
from pathlib import Path
import tempfile

from zone_core import json_bytes, read_json

MAX_RECORDS = 100_000
MAX_BYTES = 32 * 1024 * 1024


def _write_atomic(path, raw):
    if path.exists() and path.read_bytes() == raw:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temporary:
        staged = Path(temporary) / path.name
        staged.write_bytes(raw)
        staged.replace(path)


def _parts_dir(path):
    return path.with_name(path.name.removesuffix('.json.gz') + '.parts')


def _write_parts(directory, records):
    raw = json_bytes(records, compressed=True)
    if len(raw) <= MAX_BYTES:
        name = hashlib.sha256(raw).hexdigest() + '.json.gz'
        _write_atomic(directory / name, raw)
        yield name
        return
    if len(records) == 1:
        raise ValueError('A single event exceeds the gzip part size limit')
    middle = len(records) // 2
    yield from _write_parts(directory, records[:middle])
    yield from _write_parts(directory, records[middle:])


def write_events(path, records, *, metadata=None):
    """Keep the old inline layout for small lists, including capture metadata."""
    directory = _parts_dir(path)
    parts = []
    raw = None
    if len(records) <= MAX_RECORDS:
        inline = records if metadata is None else {**metadata, 'changes': records}
        raw = json_bytes(inline, compressed=True)
    if raw is None or len(raw) > MAX_BYTES:
        for start in range(0, len(records), MAX_RECORDS):
            parts.extend(_write_parts(directory, records[start:start + MAX_RECORDS]))
        raw = json_bytes({**(metadata or {}), 'count': len(records), 'parts': parts}, compressed=True)
    # Publish the index only after its immutable parts exist. A failed rebuild
    # leaves the previous index readable, and a retry can reuse completed parts.
    _write_atomic(path, raw)
    current = set(parts)
    for part in directory.glob('*.json.gz'):
        if part.name not in current:
            part.unlink()


def iter_events(path, index):
    """Read both published layouts and fail if a split archive is incomplete."""
    if isinstance(index, list):
        yield from index
        return
    if 'changes' in index:
        yield from index['changes']
        return
    directory = _parts_dir(path)
    count = 0
    for name in index['parts']:
        records = read_json(directory / name)
        count += len(records)
        yield from records
    if count != index['count']:
        raise ValueError(f'Wrong event count in {path}: expected {index["count"]}, read {count}')
