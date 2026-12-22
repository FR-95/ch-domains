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
def json_bytes(data,*,compressed=False):
    raw=json.dumps(data,ensure_ascii=True,separators=(',',':'),sort_keys=True).encode()
    return gzip.compress(raw,mtime=0) if compressed else raw
def write_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    raw=json_bytes(data,compressed=str(path).endswith('.gz'))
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


def parse_zone_details(lines):
    """Retain NS, child DS, available in-zone glue and SOA without doing extra DNS queries."""
    import ipaddress
    names={};ds={};glue={};serial=None;soa=None
    for line in lines:
        if 'Transfer failed' in line or 'communications error' in line:raise ValueError('Incomplete AXFR')
        cols=line.split()
        if len(cols)<5 or cols[2].upper()!='IN':continue
        owner=cols[0].lower().rstrip('.');kind=cols[3].upper();d=domain_name(owner)
        if owner=='ch' and kind=='SOA' and len(cols)>=11:serial=cols[6];soa=cols[4:11]
        if d and kind=='NS':
            ns=cols[4].lower().rstrip('.')
            if not HOST.fullmatch(ns):raise ValueError('Invalid NS target')
            names.setdefault(d,set()).add(ns)
        elif d and kind=='DS' and len(cols)>=8:
            record=(int(cols[4]),int(cols[5]),int(cols[6]),cols[7].upper())
            if not re.fullmatch('[0-9A-F]+',record[3]):raise ValueError('Invalid DS digest')
            ds.setdefault(d,set()).add(record)
        elif kind in ('A','AAAA') and HOST.fullmatch(owner):
            address=str(ipaddress.ip_address(cols[4]));glue.setdefault(owner,set()).add(address)
    if serial is None:raise ValueError('SOA serial missing')
    return {d:sorted(ns) for d,ns in names.items()},serial,{d:sorted(records) for d,records in ds.items()},{n:sorted(ips) for n,ips in glue.items()},soa
