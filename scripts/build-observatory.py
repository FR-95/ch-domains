#!/usr/bin/env python3
"""Reconstruct observation history from canonical snapshots, then publish compact indexes."""
import argparse,bisect,datetime,gzip,hashlib,io,json,pathlib,statistics,subprocess,tarfile,time,collections
from event_parts import iter_events,write_events
from zone_core import domain_name,read_json,write_json,shard,ns_compare
from quality import assess,timestamp
ROOT=pathlib.Path(__file__).resolve().parents[1]
def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT,stderr=subprocess.PIPE)
def daily_snapshots():
    records={}
    for line in git('log','--reverse','--format=%H\t%cI','--','ch/','ns/latest.json').decode().splitlines():
        sha,at=line.split('\t');date=datetime.datetime.fromtimestamp(timestamp(at),datetime.timezone.utc).date().isoformat()
        records[date]={'date':date,'commit':sha,'capturedAt':at,'timeSource':'git-commit','source':'FR-95/ch-domains'}
    if (ROOT/'ns/latest.json').exists():
        first=read_json(ROOT/'ns/latest.json')['baselineAt'][:10]
        for date,r in records.items():
            if date<first:continue
            try:
                meta=json.loads(git('show',r['commit']+':ns/latest.json'))
                if meta['capturedAt'][:10]==date:r.update(capturedAt=meta['capturedAt'],timeSource='capture')
            except (subprocess.CalledProcessError,KeyError,ValueError):pass
    archive=ROOT/'archive/zone-history'
    merged={}
    for filename in ('manifest.json','recovered-snapshots.json'):
        path=archive/filename
        if path.exists():
            merged.update({r['date']:r for r in read_json(path)['records']})
    merged.update(records)
    return [row for _,row in sorted(merged.items())]
def initial_names(sha):
    p=subprocess.Popen(['git','archive',sha,'ch'],cwd=ROOT,stdout=subprocess.PIPE)
    names=set()
    with tarfile.open(fileobj=p.stdout,mode='r|') as archive:
        for member in archive:
            if member.isfile() and member.name.endswith('.txt'):
                for line in archive.extractfile(member):
                    d=domain_name(line.decode().strip())
                    if d:names.add(d)
    p.stdout.close()
    if p.wait()!=0:raise RuntimeError('Failed to read initial snapshot')
    return names

def diff(prev,cur):
    added=set();removed=set()
    for raw in git('diff','--no-renames','--unified=0',prev,cur,'--','ch/').decode().splitlines():
        if raw.startswith(('+++','---')) or not raw.startswith(('+','-')):continue
        d=domain_name(raw[1:])
        if d:(added if raw[0]=='+' else removed).add(d)
    common=added&removed
    return sorted(added-common),sorted(removed-common)

def combine_deltas(first, second):
    added, removed = map(set, first)
    later_added, later_removed = map(set, second)
    return sorted((added - later_removed) | (later_added - removed)), sorted((removed - later_added) | (later_removed - added))

def bridge_delta(previous, current):
    path = ROOT/'archive/zone-history/bridges'/(current['date']+'.json.gz')
    bridge = read_json(path)
    delta = bridge['registered'], bridge['deregistered']
    # The last native capture for a day can move beyond the commit used to build the bridge.
    if previous['commit'] != bridge['previousCommit']:
        if previous['source'] != 'FR-95/ch-domains':
            raise ValueError(f'Archived start commit changed for {path}')
        delta = combine_deltas(diff(previous['commit'], bridge['previousCommit']), delta)
    if current['commit'] != bridge['currentCommit']:
        if current['source'] != 'FR-95/ch-domains':
            raise ValueError(f'Archived end commit changed for {path}')
        delta = combine_deltas(delta, diff(bridge['currentCommit'], current['commit']))
    return delta

def composition(names,date):
    hist=collections.Counter();fc=collections.Counter({c:0 for c in 'abcdefghijklmnopqrstuvwxyz'});fc.update({'digit':0,'other':0});c={'count':len(names),'generatedFor':date,'short':{'le3':0,'eq4':0,'le5':0},'hyphen':{'any':0,'multi':0},'digit':{'any':0,'startsDigit':0,'numericOnly':0},'idn':{'count':0}}
    for d in names:
        l=d[:-3];n=len(l);hist[n]+=1;fc['digit' if l[0].isdigit() else l[0] if l[0] in fc else 'other']+=1
        c['short']['le3']+=n<=3;c['short']['eq4']+=n==4;c['short']['le5']+=n<=5;c['hyphen']['any']+='-' in l;c['hyphen']['multi']+=l.count('-')>=2;c['digit']['any']+=any(x.isdigit() for x in l);c['digit']['startsDigit']+=l[0].isdigit();c['digit']['numericOnly']+=l.isdigit();c['idn']['count']+=l.startswith('xn--')
    def quant(q):
        total=0
        for n,k in sorted(hist.items()):
            total+=k
            if total>=q*len(names):return n
    c['length']={'min':min(hist),'max':max(hist),'avg':sum(n*k for n,k in hist.items())/len(names),'median':quant(.5),'p90':quant(.9),'histogram':dict(hist)};c['firstChar']=dict(fc);return c

def make_episode(domain,removed,previous,returned=None,last_absent=None):
    out={'domain':domain,'lastPresent':previous['date'],'firstAbsent':removed['date'],'lastPresentAt':previous['capturedAt'],'firstAbsentAt':removed['capturedAt'],'returnDate':None,'observedDays':None,'minDays':None,'maxDays':None,'nsBefore':None,'nsAfter':None,'nsStatus':'unknown'}
    if returned:
        out.update(returnDate=returned['date'],returnAt=returned['capturedAt'],lastAbsent=last_absent['date'],observedDays=round((timestamp(returned['capturedAt'])-timestamp(removed['capturedAt']))/86400,2),minDays=round(max(0,(timestamp(last_absent['capturedAt'])-timestamp(removed['capturedAt']))/86400),2),maxDays=round((timestamp(returned['capturedAt'])-timestamp(previous['capturedAt']))/86400,2))
    return out

def build():
    started=time.time();out=ROOT/'site/data';(out/'days').mkdir(parents=True,exist_ok=True)
    snapshots=daily_snapshots()
    if len(snapshots)<2:raise ValueError('Full git history required')
    baseline=set(gzip.open(ROOT/'archive/zone-history/baseline.txt.gz','rt').read().splitlines()) if snapshots[0].get('source')=='antoinet/chzone' else initial_names(snapshots[0]['commit']);seen=set(baseline);active=set(baseline);changed={};open_episodes={};closed=[];departures=[];rows=[];daydata={};cfirst=0;creturn=0
    for i,s in enumerate(snapshots):
        if i and s.get('source')!=snapshots[i-1].get('source'):
            added,removed=bridge_delta(snapshots[i-1],s)
        elif i and s.get('source')=='antoinet/chzone':
            archived=read_json(ROOT/'archive/zone-history/days'/(s['date']+'.json.gz'));added,removed=archived['registered'],archived['deregistered']
        else:added,removed=diff(snapshots[i-1]['commit'],s['commit']) if i else ([],[])
        first=[];returns=[]
        for d in removed:
            if d not in active:raise ValueError('Diff removes an absent domain: '+d)
            record=changed.setdefault(d,{'firstSeen':snapshots[0]['date'],'baseline':True,'returns':0,'episodes':[]})
            ep=make_episode(d,s,snapshots[i-1]);ep['startIndex']=i;open_episodes[d]=ep;departures.append(ep);active.discard(d)
        for d in added:
            if d in active:raise ValueError('Diff adds an existing domain: '+d)
            record=changed.setdefault(d,{'firstSeen':s['date'] if d not in seen else snapshots[0]['date'],'baseline':d in baseline,'returns':0,'episodes':[]})
            if d not in seen:first.append(d)
            elif d in open_episodes:
                ep=open_episodes.pop(d);ep.update(make_episode(d,snapshots[ep['startIndex']],snapshots[ep['startIndex']-1],s,snapshots[i-1]));ep['endIndex']=i;record['returns']+=1;ep['returnNumber']=record['returns'];closed.append(ep);record['episodes'].append(ep);returns.append(d)
            seen.add(d);active.add(d)
        if 'domainCount' in s and len(active)!=s['domainCount']:
            raise ValueError('Recovered domain count does not match replay: '+s['date'])
        cfirst+=len(first);creturn+=len(returns)
        r={**s,'registered':len(added),'deregistered':len(removed),'net':len(added)-len(removed),'total':len(active),'firstSeen':len(first),'returned':len(returns),'cumulativeFirstSeen':cfirst,'cumulativeReturned':creturn,'cumulativeAppearances':cfirst+creturn}
        rows.append(r);daydata[s['date']]={'date':s['date'],'registered':added,'deregistered':removed,'firstSeen':first,'returned':returns}
        if i%50==0:print('Replayed',i,'/',len(snapshots),flush=True)
    assess(rows,read_json(ROOT/'scripts/quality-overrides.json'))
    dirty=[0]
    for r in rows:dirty.append(dirty[-1]+(not r['quality']['intervalValid']))
    for ep in departures:
        start=ep['startIndex'];end=ep.get('endIndex',len(rows)-1)
        ep['reliable']=rows[start]['quality']['intervalValid'] and not rows[start]['quality']['suspect'] and (not ep['returnDate'] or rows[end]['quality']['intervalValid'] and not rows[end]['quality']['suspect']) and dirty[end+1]-dirty[start]==0
        ep['quality']='comparable' if ep['reliable'] else 'uncertain'
    reliable_by_date=collections.Counter(ep['returnDate'] for ep in closed if ep['reliable'])
    comparable_first=comparable_returned=0
    for r in rows:
        if r['quality']['intervalValid'] and not r['quality']['suspect']:comparable_first+=r['firstSeen']
        comparable_returned+=reliable_by_date[r['date']]
        r['cumulativeComparableFirstSeen']=comparable_first;r['cumulativeComparableReturned']=comparable_returned;r['cumulativeComparableAppearances']=comparable_first+comparable_returned
    # NS before/after and continuous changes start at the first real NS capture.
    ns_last_absent={};ns_changes=[];ns_by_day={};return_lookup={(ep['domain'],ep['returnDate']):ep for ep in closed}
    for p in sorted((ROOT/'ns/events').glob('*.json.gz')):
        batch=read_json(p)
        for event in iter_events(p,batch):
            event={**event,'serial':batch['serial']};d=event['domain'];day=event['at'][:10]
            if event['kind']=='removed':ns_last_absent[d]=event['before']
            if event['kind']=='added':
                ep=return_lookup.get((d,day))
                if ep:
                    ep['nsBefore']=ns_last_absent.get(d);ep['nsAfter']=event['after'];comparison=ns_compare(ep['nsBefore'],ep['nsAfter']);ep['nsStatus']=comparison['status'];ep['nsAdded']=comparison['added'];ep['nsRemoved']=comparison['removed']
            ns_changes.append(event);ns_by_day.setdefault(day,[]).append(event)
    for day,data in daydata.items():write_json(out/'days'/(day+'.json'),data)
    for day,events in ns_by_day.items():write_events(out/'ns-days'/(day+'.json.gz'),events)
    baseline_shards={f'{i:02x}':[] for i in range(256)}
    for d in baseline:baseline_shards[shard(d)].append(d)
    for key,names in baseline_shards.items():write_json(out/'lifecycle/baseline'/(key+'.json.gz'),sorted(names))
    del baseline_shards
    shards={f'{i:02x}':{} for i in range(256)}
    for d,record in changed.items():
        record['active']=d in active
        if d in open_episodes:record['openAbsence']=open_episodes[d]
        record['episodes']=[{k:v for k,v in ep.items() if k not in ('startIndex','endIndex','domain')} for ep in record['episodes']]
        shards[shard(d)][d]=record
    for key,records in shards.items():write_json(out/'lifecycle/domains'/(key+'.json.gz'),records)
    clean=[ep for ep in closed if ep['reliable']];dur=sorted(ep['observedDays'] for ep in clean)
    def quant(q):
        if not dur:return None
        pos=(len(dur)-1)*q;a=int(pos);b=min(a+1,len(dur)-1);return round(dur[a]+(dur[b]-dur[a])*(pos-a),2)
    cohorts={};capture_times=[timestamp(r['capturedAt']) for r in rows]
    for horizon in [7,30,90]:
        eligible=[]
        for ep in departures:
            start=ep['startIndex'];at=timestamp(rows[start]['capturedAt']);cut=at+horizon*86400
            if timestamp(rows[-1]['capturedAt'])<cut or not rows[start]['quality']['intervalValid'] or rows[start]['quality']['suspect']:continue
            end=min(len(rows)-1,bisect.bisect_left(capture_times,cut,lo=start))
            if ep.get('endIndex') is not None and timestamp(rows[ep['endIndex']]['capturedAt'])<=cut:
                if not ep['reliable']:continue
                end=ep['endIndex']
            if dirty[end+1]-dirty[start]:continue
            eligible.append(ep)
        returned=sum(bool(ep['returnDate']) and ep['observedDays']<=horizon for ep in eligible)
        cohorts[str(horizon)]={'eligible':len(eligible),'returned':returned,'rate':returned/len(eligible) if eligible else None}
    hist=[{'label':label,'count':sum(low<=v<high for v in dur)} for label,low,high in [('Unter 1 Tag',0,1),('1–7 Tage',1,8),('8–30 Tage',8,31),('31–90 Tage',31,91),('Über 90 Tage',91,float('inf'))]]
    nsmeta=read_json(ROOT/'ns/latest.json') if (ROOT/'ns/latest.json').exists() else None
    summary={'schema':2,'generatedAt':datetime.datetime.now(datetime.timezone.utc).isoformat(),'sourceCommit':git('rev-parse','HEAD').decode().strip(),'firstSnapshot':rows[0]['date'],'lastSnapshot':rows[-1]['date'],'baselineCount':len(baseline),'observedDomains':len(seen),'firstSeenCount':cfirst,'returnCount':len(closed),'reliableReturnCount':len(clean),'openAbsences':len(open_episodes),'excludedDays':sum(not r['quality']['intervalValid'] or r['quality']['suspect'] for r in rows),'duration':{'n':len(dur),'mean':round(statistics.mean(dur),2) if dur else None,'median':quant(.5),'p90':quant(.9)},'histogram':hist,'cohorts':cohorts,'ns':nsmeta,'nsChanges':len(ns_changes),'nsDays':sorted(ns_by_day)}
    months={}
    for ep in closed:months.setdefault(ep['returnDate'][:7],[]).append({k:v for k,v in ep.items() if k not in ('startIndex','endIndex')})
    month_index=[]
    for month,events in months.items():
        files=[]
        for start in range(0,len(events),5000):
            name=month+'-'+str(start//5000).zfill(4)+'.json.gz';write_json(out/'lifecycle/return-months'/name,events[start:start+5000]);files.append(name)
        month_index.append({'month':month,'count':len(events),'files':files})
    write_json(out/'lifecycle/return-months.json',sorted(month_index,key=lambda m:m['month']))
    summary['sources']=[{'source':src,'from':min(r['date'] for r in rows if r.get('source')==src),'to':max(r['date'] for r in rows if r.get('source')==src),'snapshots':sum(r.get('source')==src for r in rows)} for src in sorted(set(r.get('source','FR-95/ch-domains') for r in rows))]
    write_json(out/'summary.json',rows);write_json(out/'lifecycle/summary.json',summary);write_json(out/'lifecycle/returns.json.gz',[{k:v for k,v in ep.items() if k not in ('startIndex','endIndex')} for ep in closed]);write_events(out/'lifecycle/ns-changes.json.gz',ns_changes);write_json(out/'composition.json',composition(active,rows[-1]['date']))
    print(json.dumps({'snapshots':len(rows),'returns':len(closed),'reliable':len(clean),'flagged':[(r['date'],r['quality']['reasons']) for r in rows if not r['quality']['intervalValid'] or r['quality']['suspect']],'seconds':round(time.time()-started,1)}),flush=True)
if __name__=='__main__':build()
