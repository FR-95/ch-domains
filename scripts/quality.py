"""Transparent quality labels: acquisition intervals and robust anomaly screening."""
from datetime import datetime
from statistics import median
DAY=86400

def timestamp(iso):return datetime.fromisoformat(iso.replace('Z','+00:00')).timestamp()
def assess(rows,overrides=None):
    overrides=overrides or {}
    for i,r in enumerate(rows):
        p=rows[i-1] if i else None;reasons=[]
        hours=(timestamp(r['capturedAt'])-timestamp(p['capturedAt']))/3600 if p else None
        gap=(datetime.fromisoformat(r['date'])-datetime.fromisoformat(p['date'])).days if p else None
        if p and r.get('source') and p.get('source') and r['source']!=p['source']:reasons.append('Quellenwechsel; Tagesvergleich nur eingeschränkt vergleichbar')
        if not p:reasons.append('Erster Bestand; kein Tagesvergleich')
        elif gap!=1:reasons.append(f'Vergleich über {gap} Kalendertage')
        if p and p.get('total',0)>10000 and (r['registered']+r['deregistered'])/p['total']>.1:reasons.append('Mehr als 10 % des Bestands verändert; möglicher Teilbestand oder Formatwechsel')
        if hours is not None and not 18<=hours<=30:reasons.append(f'Abrufabstand {hours:.1f} Stunden statt ungefähr 24 Stunden')
        if i>1 and rows[i-1]['quality']['gapDays'] and rows[i-1]['quality']['gapDays']>1:reasons.append('Erster Vergleich nach einer Erfassungslücke; Nachlauf möglich')
        r['quality']={'intervalValid':not reasons,'suspect':False,'reasons':reasons,'gapDays':gap,'elapsedHours':round(hours,2) if hours is not None else None,'screening':[]}
    for i,r in enumerate(rows):
        if not r['quality']['intervalValid']:continue
        wd=datetime.fromisoformat(r['date']).weekday();at=timestamp(r['capturedAt'])
        candidates=[x for x in rows if x is not r and x['quality']['intervalValid'] and abs(timestamp(x['capturedAt'])-at)<=56*DAY and datetime.fromisoformat(x['date']).weekday()==wd]
        if len(candidates)<6:candidates=[x for x in rows if x is not r and x['quality']['intervalValid'] and abs(timestamp(x['capturedAt'])-at)<=28*DAY]
        if len(candidates)<12 and len(candidates)<6:continue
        for key in ['registered','deregistered','net']:
            values=[x.get(key,x['registered']-x['deregistered']) for x in candidates]
            med=median(values);mad=median(abs(x-med) for x in values);value=r.get(key,r['registered']-r['deregistered']);delta=abs(value-med)
            scale=max(mad,75);score=.6745*delta/scale
            if score>3.5 and delta>max(500,abs(med)*.5):
                r['quality']['suspect']=True;r['quality']['screening'].append({'metric':key,'median':med,'mad':mad,'score':round(score,2),'n':len(values)})
        if r['quality']['suspect']:r['quality']['reasons'].append('Statistisch auffällig (Median/MAD); kein bestätigter Erfassungsfehler')
        override=overrides.get(r['date'])
        if override:
            r['quality']['override']=override
            if override['status']=='valid':r['quality']['suspect']=False
            else:r['quality']['intervalValid']=False
            r['quality']['reasons'].append(override['reason'])
    return rows
