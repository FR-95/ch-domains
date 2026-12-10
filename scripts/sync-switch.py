#!/usr/bin/env python3
"""Retain published SWITCH files, provenance and compact cross-domain indexes."""
import ast,concurrent.futures,csv,datetime,gzip,hashlib,html,io,json,pathlib,re,urllib.request,urllib.parse,collections,sys
from html.parser import HTMLParser
from zone_core import write_json,read_json,shard
ROOT=pathlib.Path(__file__).resolve().parents[1]
PAGES=['domains','dnssec','market','countries','holders','disputes','dns']
CSV_PATHS={'stock':'domains_ch_monthly.csv','dnssec':'dnssec_monthly_ch.csv','dnssecShare':'dnssec_percent_monthly_ch.csv','dnsQueries':'average-queries-ch.csv'}
NOW=datetime.datetime.now(datetime.timezone.utc).isoformat()
class LinkParser(HTMLParser):
    def __init__(self):super().__init__();self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            url=dict(attrs).get('href','')
            if any(t in url for t in ('top1000_','jsonl.gz')):self.links.append(urllib.parse.urljoin('https://portal.switch.ch',url))
def fetch(url,path,immutable=False):
    if immutable and path.exists():return path.read_bytes()
    request=urllib.request.Request(url,headers={'User-Agent':'CH-Observatory-research/3.0 (+https://github.com/FR-95/ch-domains)'})
    with urllib.request.urlopen(request,timeout=90) as r:data=r.read()
    if not data:raise ValueError('Empty source file: '+url)
    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data);return data

def date_value(s,us=False):
    for fmt in (['%d/%m/%Y','%Y-%m-%d'] if us else ['%d.%m.%Y','%d.%m.%y','%Y-%m-%d']):
        try:return datetime.datetime.strptime(s.strip(),fmt).date().isoformat()
        except ValueError:pass
    return None

def parse_series(data,key):
    reader=csv.reader(io.StringIO(data.decode('utf-8-sig')));header=next(reader);rows=[]
    for cells in reader:
        if len(cells)<2:continue
        date=date_value(cells[0],key=='dnsQueries')
        if not date:continue
        values=[]
        try:
            for c in cells[1:]:values.append(float(c.replace('%','').strip()) if c.strip() else None)
        except ValueError:continue
        rows.append({'date':date,'values':values})
    if not rows:raise ValueError('Series contains no dated values')
    return {'key':key,'columns':header[1:],'rows':sorted(rows,key=lambda x:x['date']),'source':'https://www.nic.ch/statistics-data/'+CSV_PATHS[key],'unit':'queries/second on measured servers' if key=='dnsQueries' else 'percent' if key=='dnssecShare' else 'domains'}

def parse_top(data,month):
    reader=csv.DictReader(io.StringIO(data.decode('utf-8-sig')));out=[]
    for row in reader:
        vals=list(row.values())
        if len(vals)<2:continue
        try:metric=float(vals[1]);metric=int(metric) if metric.is_integer() else metric
        except (ValueError,TypeError):continue
        domain=vals[0].lower().rstrip('.')
        if not domain.endswith('.ch'):continue
        out.append({'domain':domain,'value':metric})
    # Preserve the published ordering, including ties.
    for rank,r in enumerate(out,1):r['rank']=rank
    if len(out)<900:raise ValueError('Unexpectedly short Top 1000 file')
    return {'month':month,'metric':'distinct-resolvers' if month<'2019-02' else 'distinct-AS','rows':out,'source':f'https://portal.switch.ch/open-data/top1000/top1000_{month.replace("-","")}.csv'}

def parse_health(path):
    counts=collections.Counter();errors=collections.Counter();types=collections.Counter();tests=collections.Counter();details=[];header=None;footer=None;total=0
    with gzip.open(path,'rt',encoding='utf-8') as f:
        for line in f:
            row=json.loads(line);typ=row.get('type','UNKNOWN');types[typ]+=1
            if typ=='HEADER':header=row;continue
            if typ=='FOOTER':footer=row;continue
            total+=1
            for t in row.get('testresults') or []:
                key=t.get('identifier','UNKNOWN');passed=t.get('success');tests[key]+=1;counts[key+'|'+str(passed).lower()]+=1
                if passed is False:errors[t.get('errorcode') or 'UNSPECIFIED']+=1
            details.append(row)
    return {'date':re.search(r'(\d{8})',path.name).group(1),'records':total,'types':dict(types),'tests':[{'identifier':k,'total':n,'passed':counts[k+'|true'],'failed':counts[k+'|false'],'unknown':n-counts[k+'|true']-counts[k+'|false']} for k,n in sorted(tests.items())],'errors':dict(errors),'header':header,'footer':footer},details

def extract_aggregate(page,text):
    # Extract literal chart arrays, never execute the source page's scripts.
    pairs=[]
    for name,val in re.findall(r"(?<![A-Za-z_])name\s*:\s*['\"]([^'\"]+)['\"]\s*,\s*y\s*:\s*([0-9.]+)",text):pairs.append({'name':html.unescape(name),'value':float(val)})
    if page=='market':return {'groups':[{'name':'TLD-Marktanteil bei Schweizer Haltern','rows':pairs,'unit':'percent'}]}
    groups=[]
    for m in re.finditer(r"(?:(?<![A-Za-z_])name\s*:\s*['\"]([^'\"]+)['\"]|['\"]name['\"]\s*:\s*['\"]([^'\"]+)['\"])",text):
        label=m.group(1) or m.group(2);tail=text[m.end():];dm=re.search(r'(?:["\']?data["\']?)\s*:\s*\[',tail)
        if not dm:continue
        snippet=tail[dm.end():];depth=1;quote=None;escape=False;stop=len(snippet)
        for j,ch in enumerate(snippet):
            if quote:
                if escape:escape=False
                elif ch=='\\':escape=True
                elif ch==quote:quote=None
            elif ch in ('\"',"'"):quote=ch
            elif ch=='[':depth+=1
            elif ch==']':
                depth-=1
                if depth==0:stop=j;break
        snippet=snippet[:stop];rows=[]
        for name,val in re.findall(r"\[\s*['\"]([^'\"]+)['\"]\s*,\s*([0-9.]+)\s*\]",snippet):rows.append({'name':html.unescape(name),'value':float(val)})
        if rows:groups.append({'name':label,'rows':rows,'unit':'percent'})
    if page=='disputes':
        groups=[]
        charts=re.split(r'(?:Highcharts\.(?:chart|Chart)|\.highcharts)\(',text)[1:]
        for chart in charts:
            cm=re.search(r'categories\s*:\s*\[([^\]]+)\]',chart)
            if not cm:continue
            years=re.findall(r"['\"](\d{4})['\"]",cm.group(1))
            for name,values in re.findall(r"(?<![A-Za-z_])name\s*:\s*['\"]([^'\"]+)['\"]\s*,\s*data\s*:\s*\[([^\]]+)\]",chart):
                nums=[float(x.strip()) for x in values.split(',') if x.strip()]
                if len(nums)==len(years):groups.append({'name':html.unescape(name),'rows':[{'name':y,'value':n} for y,n in zip(years,nums)],'unit':'cases'})
    # Drop exact duplicates from nested chart metadata.
    unique=[];seen=set()
    for g in groups:
        key=json.dumps(g,sort_keys=True)
        if key not in seen:unique.append(g);seen.add(key)
    return {'groups':unique}

def sync():
    raw=ROOT/'open-data/raw';out=ROOT/'site/data/switch';out.mkdir(parents=True,exist_ok=True);issues=[]
    portal_url='https://portal.switch.ch/pub/open-data/'
    try:portal=fetch(portal_url,raw/'pages/open-data.html').decode();parser=LinkParser();parser.feed(portal)
    except Exception as err:
        issues.append(str(err));portal=(raw/'pages/open-data.html').read_text() if (raw/'pages/open-data.html').exists() else '';parser=LinkParser();parser.feed(portal)
    urls=sorted(set(parser.links));health_urls=[u for u in urls if '.jsonl.gz' in u];top_urls=[u for u in urls if 'top1000_' in u]
    def download(u):
        name=u.rsplit('/',1)[-1];path=raw/('health' if '.gz' in name else 'top1000')/name
        try:fetch(u,path,immutable=True)
        except Exception as ex:return u,str(ex)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for result in pool.map(download,urls):
            if result:issues.append(result)
    series={}
    for key,name in CSV_PATHS.items():
        try:series[key]=parse_series(fetch('https://www.nic.ch/statistics-data/'+name,raw/'statistics'/name),key)
        except Exception as ex:
            issues.append(str(ex))
            if (out/'series.json').exists():series[key]=read_json(out/'series.json').get(key)
    aggregates=[]
    for page in PAGES:
        url='https://www.nic.ch/de/statistics/'+page+'/'
        try:text=fetch(url,raw/'pages'/(page+'.html')).decode()
        except Exception as ex:issues.append(str(ex));continue
        if page in ['market','countries','holders','disputes']:aggregates.append({'key':page,'source':url,'retrievedAt':NOW,'observationDate':None,**extract_aggregate(page,text)})
    top=[];rank_index=collections.defaultdict(list)
    for p in sorted((raw/'top1000').glob('top1000_*.csv')):
        digits=re.search(r'(\d{6})',p.name).group(1);month=digits[:4]+'-'+digits[4:]
        try:
            data=parse_top(p.read_bytes(),month);top.append({'month':month,'metric':data['metric'],'count':len(data['rows']),'source':data['source']});write_json(out/'top1000'/(month+'.json'),data)
            for r in data['rows']:rank_index[r['domain']].append({'month':month,'rank':r['rank'],'value':r['value'],'metric':data['metric']})
        except Exception as ex:issues.append(str(ex))
    rank_shards={f'{i:02x}':{} for i in range(256)}
    for domain,history in rank_index.items():rank_shards[shard(domain)][domain]=history
    for k,data in rank_shards.items():write_json(out/'top-history'/(k+'.json.gz'),data)
    health=[];latest_details=[]
    for p in sorted((raw/'health').glob('*.jsonl.gz')):
        try:
            data,details=parse_health(p);data['date']=datetime.datetime.strptime(data['date'],'%Y%m%d').date().isoformat();data['source']='https://portal.switch.ch/open-data/healthreport/'+p.name;health.append(data)
            write_json(out/'health-days'/(data['date']+'.json.gz'),details);latest_details=details
        except Exception as ex:issues.append(str(ex))
    detail_index=collections.defaultdict(list)
    for r in latest_details:
        for key in set(filter(None,[r.get('domain'),r.get('nsname')])):detail_index[key.lower().rstrip('.')].append(r)
    health_shards={f'{i:02x}':{} for i in range(256)}
    for d,records in detail_index.items():health_shards[shard(d)][d]=records
    for k,data in health_shards.items():write_json(out/'health-index'/(k+'.json.gz'),data)
    write_json(out/'series.json',series);write_json(out/'aggregates.json',aggregates);write_json(out/'top1000-index.json',top);write_json(out/'health-summary.json',health)
    sources=[{'id':'stock','title':'Registrierter .ch-Bestand','kind':'monthly aggregate','source':'https://www.nic.ch/de/statistics/domains/','from':series.get('stock',{}).get('rows',[{}])[0].get('date'),'to':series.get('stock',{}).get('rows',[{}])[-1].get('date'),'records':len(series.get('stock',{}).get('rows',[]))}, {'id':'top1000','title':'Top 1000 DNS-Nachfrage','kind':'monthly ranking','source':portal_url,'from':top[0]['month'] if top else None,'to':top[-1]['month'] if top else None,'records':len(top),'methodBreaks':['2019-02: Wechsel von Resolvern zu AS; AS-Werte im Februar 2019 laut Quelle teilweise doppelt gezählt']}, {'id':'health','title':'DNS Health Report','kind':'daily probe records','source':portal_url,'from':health[0]['date'] if health else None,'to':health[-1]['date'] if health else None,'records':sum(x['records'] for x in health),'coverage':'Nur veröffentlichte Messungen; fehlender Eintrag ist kein bestandener Test.'}]
    for key in ['dnssec','dnssecShare','dnsQueries']:
        s=series.get(key)
        if s:sources.append({'id':key,'title':key,'kind':'aggregate time series','source':s['source'],'from':s['rows'][0]['date'],'to':s['rows'][-1]['date'],'records':len(s['rows'])})
    manifest={'schema':1,'retrievedAt':NOW,'sources':sources,'topMonths':len(top),'healthDays':len(health),'healthLatest':health[-1]['date'] if health else None,'issues':issues,'rawFiles':[]}
    for p in sorted(raw.rglob('*')):
        if p.is_file():manifest['rawFiles'].append({'path':str(p.relative_to(ROOT)),'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
    write_json(out/'manifest.json',manifest);print(json.dumps({'months':len(top),'healthDays':len(health),'healthRecords':sum(x['records'] for x in health),'issues':issues,'series':{k:len(v['rows']) for k,v in series.items() if v}}),flush=True)
if __name__=='__main__':sync()
