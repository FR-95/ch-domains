#!/usr/bin/env python3
"""Validate an AXFR before replacing any snapshot; retain NS deltas and provenance."""
import argparse,datetime,hashlib,json,pathlib,shutil,tempfile
from event_parts import write_events
from zone_core import parse_zone_details,read_json,write_json,shard
ROOT=pathlib.Path(__file__).resolve().parents[1]
def capture(zone,root=ROOT,minimum=2000000):
    with open(zone,encoding='utf-8') as f:current,serial,ds,glue,soa=parse_zone_details(f)
    if len(current)<minimum:raise ValueError('Implausibly small zone: snapshot preserved')
    meta=root/'ns/latest.json';old=read_json(meta) if meta.exists() else None
    if old and len(current)<old['count']*.95:raise ValueError('Zone shrank by more than 5%; manual review required')
    at=datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z')
    if old and serial==old['serial']:print('Unchanged SOA serial; preserving previous capture');return
    buckets={f'{i:02x}':{} for i in range(256)}
    for d,ns in current.items():buckets[shard(d)][d]=ns
    tech_old=(root/'zone/latest.json').exists();glue_changes=[]
    changes=[];technical={f'{i:02x}':{} for i in range(256)};glue_shards={f'{i:02x}':{} for i in range(256)}
    for d,records in ds.items():technical[shard(d)][d]=records
    for n,addresses in glue.items():glue_shards[shard(n)][n]=addresses
    for key,bucket in buckets.items():
        path=root/'ns/current'/f'{key}.json.gz';previous=read_json(path) if old and path.exists() else {}
        if old:
            for d in previous.keys()|bucket.keys():
                before,after=previous.get(d),bucket.get(d)
                if before!=after:changes.append({'domain':d,'before':before,'after':after,'kind':'added' if before is None else 'removed' if after is None else 'changed','at':at})
        write_json(path,bucket)
        ds_path=root/'zone/ds'/(key+'.json.gz');old_ds=read_json(ds_path) if ds_path.exists() else {};new_ds=technical[key]
        if old and tech_old:
            for d in old_ds.keys()|new_ds.keys():
                before_ds,after_ds=old_ds.get(d),new_ds.get(d)
                # JSON turns the parsed DS tuples into lists on disk.
                if (None if before_ds is None else [tuple(record) for record in before_ds]) != after_ds:
                    changes.append({'domain':d,'before':previous.get(d),'after':bucket.get(d),'dsBefore':before_ds,'dsAfter':after_ds,'kind':'dnssec','at':at})
        write_json(ds_path,new_ds)
        glue_path=root/'zone/glue'/(key+'.json.gz');previous_glue=read_json(glue_path) if glue_path.exists() else {}
        if tech_old:
            for name in previous_glue.keys()|glue_shards[key].keys():
                if previous_glue.get(name)!=glue_shards[key].get(name):glue_changes.append({'name':name,'before':previous_glue.get(name),'after':glue_shards[key].get(name),'at':at})
        write_json(glue_path,glue_shards[key])
    write_json(root/'zone/events'/(at.replace(':','')+'-'+serial+'.json.gz'),{'capturedAt':at,'serial':serial,'baseline':not tech_old,'changes':glue_changes})
    raw_bytes=pathlib.Path(zone).read_bytes()
    write_json(root/'zone/latest.json',{'schema':1,'capturedAt':at,'serial':serial,'soa':soa,'domains':len(current),'dnssecDomains':len(ds),'glueNames':len(glue),'rawSha256':hashlib.sha256(raw_bytes).hexdigest(),'rawBytes':len(raw_bytes),'retainedTypes':['NS','DS','A','AAAA','SOA'],'omittedTypes':['RRSIG','NSEC3']})
    metadata={'schema':1,'capturedAt':at,'serial':serial,'baseline':old is None,'previousAt':old['capturedAt'] if old else None}
    changes.sort(key=lambda x:x['domain'])
    write_events(root/'ns/events'/(at.replace(':','')+'-'+serial+'.json.gz'),changes,metadata=metadata)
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
