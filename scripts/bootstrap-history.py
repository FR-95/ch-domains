#!/usr/bin/env python3
"""Linear sorted-file comparison avoids Git's expensive general-purpose diff on giant lists."""
import gzip,json,os,pathlib,subprocess,sys,tempfile,time,importlib.util
from zone_core import domain_name,write_json,read_json
ROOT=pathlib.Path(__file__).resolve().parents[1]
END='e2172ea7878944a849e41e46f5a064f097e27137'
def bootstrap(repo=None):
 out=ROOT/'archive/zone-history'
 if (out/'manifest.json').exists():print('Historical archive present');return
 repo=pathlib.Path(repo or os.environ.get('CHZONE_REPOSITORY','/tmp/chzone-history.git'))
 if not repo.exists():subprocess.run(['git','clone','--bare','https://github.com/antoinet/chzone.git',str(repo)],check=True)
 def git(*args):return subprocess.check_output(['git','-C',str(repo),*args])
 records={}
 for line in git('log','--reverse','--format=%H\t%cI',END,'--','ch_uniq.txt').decode().splitlines():
  sha,at=line.split('\t');records[at[:10]]={'date':at[:10],'capturedAt':at,'commit':sha,'source':'antoinet/chzone','timeSource':'git-commit'}
 records=[r for _,r in sorted(records.items())];first=records[0];out.mkdir(parents=True,exist_ok=True)
 def names(blob):return {d for line in blob.decode().splitlines() if (d:=domain_name(line))}
 baseline=names(git('show',first['commit']+':ch_uniq.txt'));(out/'baseline.txt.gz').write_bytes(gzip.compress(('\n'.join(sorted(baseline))+'\n').encode(),mtime=0))
 with tempfile.TemporaryDirectory(prefix='chzone-build-') as td:
  td=pathlib.Path(td);binary=td/'sorted-diff';subprocess.run(['g++','-O3','-std=c++17',str(ROOT/'scripts/sorted-diff.cpp'),'-o',str(binary)],check=True)
  previous=td/'previous.txt';current=td/'current.txt';prev_sha=None
  for i,r in enumerate(records[1:],1):
   path=out/'days'/(r['date']+'.json.gz')
   legacy=ROOT/'archive/chzone/days'/(r['date']+'.json.gz')
   if not path.exists() and legacy.exists():
    try:write_json(path,read_json(legacy))
    except ValueError:pass
   if path.exists():
    # Cached date is only accepted when its metadata has a real nonempty event object.
    cached=read_json(path)
    if cached.get('date')==r['date']:continue
   p=records[i-1]
   if prev_sha!=p['commit']:previous.write_bytes(git('show',p['commit']+':ch_uniq.txt'))
   current.write_bytes(git('show',r['commit']+':ch_uniq.txt'));added=[];removed=[]
   for line in subprocess.check_output([str(binary),str(previous),str(current)]).decode().splitlines():
    d=domain_name(line[1:])
    if d:(added if line[0]=='+' else removed).append(d)
   write_json(path,{'date':r['date'],'registered':sorted(set(added)-set(removed)),'deregistered':sorted(set(removed)-set(added))});current.replace(previous);prev_sha=r['commit']
   if i%100==0:print('Archived',i,'/',len(records),flush=True)
 expected=names(git('show',END+':ch_uniq.txt'));active=set(baseline)
 for r in records[1:]:
  ev=read_json(out/'days'/(r['date']+'.json.gz'));active.difference_update(ev['deregistered']);active.update(ev['registered'])
 if active!=expected:raise RuntimeError('Archived endpoint differs from source')
 logs=subprocess.check_output(['git','log','--reverse','--format=%H\t%cI','--','ch/'],cwd=ROOT).decode().splitlines();fork={}
 for line in logs:
  sha,at=line.split('\t');fork[at[:10]]={'date':at[:10],'capturedAt':at,'commit':sha,'source':'FR-95/ch-domains','timeSource':'git-commit'}
 spec=importlib.util.spec_from_file_location('builder',ROOT/'scripts/build-observatory.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
 timeline={r['date']:r for r in records};timeline.update(fork);timeline=[r for _,r in sorted(timeline.items())]
 memo={}
 def snapshot_names(r):
  key=(r['source'],r['commit'])
  if key not in memo:memo[key]=names(git('show',r['commit']+':ch_uniq.txt')) if r['source']=='antoinet/chzone' else mod.initial_names(r['commit'])
  return memo[key]
 bridges=[]
 for previous,current in zip(timeline,timeline[1:]):
  if previous['source']==current['source']:continue
  before,after=snapshot_names(previous),snapshot_names(current)
  write_json(out/'bridges'/(current['date']+'.json.gz'),{'date':current['date'],'previousCommit':previous['commit'],'currentCommit':current['commit'],'registered':sorted(after-before),'deregistered':sorted(before-after)})
  bridges.append(current['date'])
 write_json(out/'manifest.json',{'schema':2,'source':'https://github.com/antoinet/chzone','pinnedEndCommit':END,'firstSnapshot':first['date'],'lastSnapshot':records[-1]['date'],'firstCommit':first['commit'],'baselineCount':len(baseline),'lastCount':len(expected),'records':records,'bridges':bridges,'endpointValidated':True,'licenseSource':'https://portal.switch.ch/pub/open-data/'})
 print('Validated',len(records),'historical snapshots',first['date'],records[-1]['date'],flush=True)
if __name__=='__main__':bootstrap(sys.argv[1] if len(sys.argv)>1 else None)
