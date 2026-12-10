"""Canonical domain and NS parsing shared by collection, analysis and tests."""
import re, hashlib, json, gzip
DOMAIN=re.compile(r'^(?!-)[a-z0-9-]{1,63}(?<!-)\.ch$')
HOST=re.compile(r'^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]+$')
def domain_name(value):
    value=value.strip().lower().rstrip('.')
    return value if DOMAIN.fullmatch(value) else None

def shard(domain): return hashlib.sha256(domain.encode()).hexdigest()[:2]
def read_json(path):
    opener=gzip.open if str(path).endswith('.gz') else open
    with opener(path,'rt',encoding='utf-8') as f:return json.load(f)
def write_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    raw=json.dumps(data,ensure_ascii=True,separators=(',',':'),sort_keys=True).encode()
    if str(path).endswith('.gz'):raw=gzip.compress(raw,mtime=0)
    if not path.exists() or path.read_bytes()!=raw:path.write_bytes(raw)

def parse_zone(lines):
    names={};serial=None
    for line in lines:
        if 'Transfer failed' in line or 'communications error' in line:raise ValueError('Incomplete AXFR')
        cols=line.split()
        if len(cols)<5 or cols[2].upper()!='IN':continue
        owner=cols[0].lower().rstrip('.');kind=cols[3].upper()
        if owner=='ch' and kind=='SOA' and len(cols)>=7:serial=cols[6]
        domain=domain_name(owner)
        if domain and kind=='NS':
            ns=cols[4].lower().rstrip('.')
            if not HOST.fullmatch(ns):raise ValueError('Invalid NS target')
            names.setdefault(domain,set()).add(ns)
    if serial is None:raise ValueError('SOA serial missing')
    return {d:sorted(ns) for d,ns in names.items()},serial

def ns_compare(before,after):
    if before is None or after is None:return {'status':'unknown','added':[],'removed':[]}
    b,a=set(before),set(after)
    return {'status':'unchanged' if a==b else 'partial' if a&b else 'replaced','added':sorted(a-b),'removed':sorted(b-a)}
