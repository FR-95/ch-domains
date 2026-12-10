#!/usr/bin/env python3
"""Validate an AXFR before replacing any snapshot; retain NS deltas and provenance."""
import argparse,datetime,json,pathlib,shutil,tempfile
from zone_core import parse_zone,read_json,write_json,shard
ROOT=pathlib.Path(__file__).resolve().parents[1]
def capture(zone,root=ROOT,minimum=2000000):
    with open(zone,encoding='utf-8') as f:current,serial=parse_zone(f)
    if len(current)<minimum:raise ValueError('Implausibly small zone: snapshot preserved')
    meta=root/'ns/latest.json';old=read_json(meta) if meta.exists() else None
    if old and len(current)<old['count']*.95:raise ValueError('Zone shrank by more than 5%; manual review required')
    at=datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z')
    if old and serial==old['serial']:print('Unchanged SOA serial; preserving previous capture');return
    buckets={f'{i:02x}':{} for i in range(256)}
    for d,ns in current.items():buckets[shard(d)][d]=ns
    changes=[]
    for key,bucket in buckets.items():
        path=root/'ns/current'/f'{key}.json.gz';previous=read_json(path) if old and path.exists() else {}
        if old:
            for d in previous.keys()|bucket.keys():
                before,after=previous.get(d),bucket.get(d)
                if before!=after:changes.append({'domain':d,'before':before,'after':after,'kind':'added' if before is None else 'removed' if after is None else 'changed','at':at})
        write_json(path,bucket)
    event={'schema':1,'capturedAt':at,'serial':serial,'baseline':old is None,'previousAt':old['capturedAt'] if old else None,'changes':sorted(changes,key=lambda x:x['domain'])}
    write_json(root/'ns/events'/(at.replace(':','')+'-'+serial+'.json.gz'),event)
    write_json(meta,{'schema':1,'capturedAt':at,'serial':serial,'count':len(current),'baselineAt':old.get('baselineAt',old['capturedAt']) if old else at})
    # Build a complete staged name list, including removal of now-empty prefix files.
    stage=pathlib.Path(tempfile.mkdtemp(prefix='ch-snapshot-',dir=root))
    try:
        groups={}
        for d in sorted(current):groups.setdefault(d[:2],[]).append(d)
        for prefix,domains in groups.items():
            p=stage/prefix[0]/(prefix+'.txt');p.parent.mkdir(exist_ok=True);p.write_text('\n'.join(domains)+'\n')
        target=root/'ch';backup=root/'ch.previous'
        if backup.exists():shutil.rmtree(backup)
        if target.exists():target.rename(backup)
        stage.rename(target)
        if backup.exists():shutil.rmtree(backup)
    finally:
        if stage.exists():shutil.rmtree(stage)
    lines=[]
    for p in sorted((root/'ch').rglob('*.txt')):lines.append(f'{len(p.read_text().splitlines()):8d} {p.relative_to(root)}')
    (root/'ch-summary.txt').write_text('\n'.join(lines)+f'\n{len(current):8d} total\n')
    print(f'Captured {len(current)} delegated .ch domains; {len(changes)} NS changes; baseline={old is None}')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('zone');a=p.parse_args();capture(a.zone)
