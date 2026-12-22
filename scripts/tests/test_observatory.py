import sys,pathlib,unittest,importlib.util,tempfile
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from event_parts import iter_events,write_events
from zone_core import json_bytes,parse_zone,ns_compare,domain_name,read_json,write_json
from quality import assess
spec=importlib.util.spec_from_file_location('capture',pathlib.Path(__file__).resolve().parents[1]/'capture-zone.py');capture=importlib.util.module_from_spec(spec);spec.loader.exec_module(capture)
class ObservatoryTests(unittest.TestCase):
    def test_only_delegation_ns_are_retained(self):
        names,serial=parse_zone(['ch. 900 IN SOA a.nic.ch. hostmaster.nic.ch. 2026121000 10 20 30 40','EXAMPLE.ch. 900 IN NS NS2.Example.NET.','example.ch. 900 IN NS ns1.example.net.','ns1.example.ch. 900 IN A 192.0.2.1','ch. 900 IN NS a.nic.ch.','example.ch. 900 IN RRSIG NS 13 2 900 0'])
        self.assertEqual(serial,'2026121000');self.assertEqual(names,{'example.ch':['ns1.example.net','ns2.example.net']})
    def test_ns_sets_and_unknown_baseline(self):
        self.assertEqual(ns_compare(['ns2.a.ch','ns1.a.ch'],['ns1.a.ch','ns2.a.ch'])['status'],'unchanged')
        self.assertEqual(ns_compare(['ns1.a.ch'],['ns1.b.ch'])['status'],'replaced')
        self.assertEqual(ns_compare(['ns1.a.ch'],['ns1.a.ch','ns2.a.ch'])['added'],['ns2.a.ch'])
        self.assertEqual(ns_compare(None,['ns1.b.ch'])['status'],'unknown')
    def test_failed_transfer_preserves_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td);(root/'ch').mkdir();old=root/'ch/old.txt';old.write_text('example.ch\n');zone=root/'zone.txt';zone.write_text(';; Transfer failed.\n')
            with self.assertRaises(ValueError):capture.capture(zone,root,minimum=1)
            self.assertEqual(old.read_text(),'example.ch\n');self.assertFalse((root/'ns').exists())
    def test_valid_capture_and_ns_replacement(self):
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td);zone=root/'zone.txt'
            for serial,ns in [(2026121000,'ns1.a.net.'),(2026121100,'ns1.b.net.')]:
                zone.write_text(f'ch. 1 IN SOA a.nic.ch. hostmaster.nic.ch. {serial} 1 1 1 1\nexample.ch. 1 IN NS {ns}\n')
                capture.capture(zone,root,minimum=1)
            current=read_json(root/'ns/current'/(__import__('zone_core').shard('example.ch')+'.json.gz'))
            self.assertEqual(current['example.ch'],['ns1.b.net'])
    def test_capture_records_only_real_ds_changes(self):
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td);zone=root/'zone.txt'
            for serial,digest in [(1,'ABCD'),(2,'ABCD'),(3,'1234'),(4,None)]:
                records=[f'ch. 1 IN SOA a.nic.ch. hostmaster.nic.ch. {serial} 1 1 1 1',
                         'example.ch. 1 IN NS ns1.a.net.']
                if digest is not None:
                    records.append(f'example.ch. 1 IN DS 12345 13 2 {digest}')
                zone.write_text('\n'.join(records)+'\n')
                capture.capture(zone,root,minimum=1)
            events={}
            for path in (root/'ns/events').glob('*.json.gz'):
                batch=read_json(path)
                events[batch['serial']]=list(iter_events(path,batch))
            self.assertEqual(events['2'],[])
            self.assertEqual(len(events['3']),1)
            self.assertEqual(events['3'][0]['kind'],'dnssec')
            self.assertEqual(events['3'][0]['dsBefore'],[[12345,13,2,'ABCD']])
            self.assertEqual(events['3'][0]['dsAfter'],[[12345,13,2,'1234']])
            self.assertEqual(len(events['4']),1)
            self.assertIsNone(events['4'][0]['dsAfter'])
    def test_multi_day_intervals_and_recovery_are_not_daily_values(self):
        rows=[{'date':d,'capturedAt':d+'T01:00:00Z','registered':100,'deregistered':50,'total':1000} for d in ['2026-01-01','2026-01-02','2026-01-06','2026-01-07','2026-01-08']]
        assess(rows);self.assertTrue(rows[1]['quality']['intervalValid']);self.assertFalse(rows[2]['quality']['intervalValid']);self.assertFalse(rows[3]['quality']['intervalValid']);self.assertTrue(rows[4]['quality']['intervalValid'])
    def test_outlier_is_labeled_not_changed_or_called_an_outage(self):
        import datetime
        rows=[]
        for i in range(60):
            d=(datetime.date(2026,1,1)+datetime.timedelta(days=i)).isoformat();rows.append({'date':d,'capturedAt':d+'T01:00:00Z','registered':1000+i%5,'deregistered':600+i%5})
        rows[30]['registered']=4000;assess(rows)
        self.assertTrue(rows[30]['quality']['suspect']);self.assertTrue(rows[30]['quality']['intervalValid']);self.assertEqual(rows[30]['registered'],4000)

class EventPartsTests(unittest.TestCase):
    def test_compressed_size_limit_keeps_every_record_in_order(self):
        records=[{'domain':name+'.ch'} for name in ('alpha','beta','gamma','alpha')]
        limit=max(len(json_bytes([record],compressed=True)) for record in records)
        with tempfile.TemporaryDirectory() as td, patch('event_parts.MAX_BYTES',limit):
            path=pathlib.Path(td)/'events.json.gz'
            write_events(path,records,metadata={'serial':'42'})
            index=read_json(path)
            self.assertEqual(index['serial'],'42')
            self.assertEqual(index['count'],len(records))
            self.assertEqual(len(index['parts']),len(records))
            self.assertEqual(list(iter_events(path,index)),records)
            for name in index['parts']:
                self.assertLessEqual((path.parent/'events.parts'/name).stat().st_size,limit)

class HistoryReplayTests(unittest.TestCase):
    def test_recovered_snapshot_between_updated_native_captures(self):
        import contextlib,io,os,subprocess
        spec=importlib.util.spec_from_file_location('analyzer',pathlib.Path(__file__).resolve().parents[1]/'build-observatory.py')
        analyzer=importlib.util.module_from_spec(spec);spec.loader.exec_module(analyzer)
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td);analyzer.ROOT=root
            def git(*args,env=None):
                return subprocess.check_output(['git',*args],cwd=root,env=env,stderr=subprocess.PIPE).decode().strip()
            def capture(day,hour,names):
                at=f'2026-12-{day}T{hour}:00:00Z'
                (root/'ch/snapshot.txt').write_text('\n'.join(names)+'\n')
                git('add','ch')
                git('commit','-m','snapshot',env=dict(os.environ,GIT_AUTHOR_DATE=at,GIT_COMMITTER_DATE=at))
                return git('rev-parse','HEAD')
            git('init');git('config','user.email','test@example.invalid');git('config','user.name','Observation test')
            (root/'ch').mkdir()
            (root/'scripts').mkdir();(root/'scripts/quality-overrides.json').write_text('{}')
            first=capture('11','01',['alpha.ch'])
            capture('11','02',['alpha.ch','stale.ch'])
            last=capture('13','01',['alpha.ch'])
            capture('13','02',['alpha.ch','new.ch'])
            archive=root/'archive/zone-history'
            write_json(archive/'recovered-snapshots.json',{'records':[{
                'date':'2026-12-12','capturedAt':'2026-12-12T02:00:00Z','commit':'upstream',
                'source':'antoinet/chzone','domainCount':2}]})
            write_json(archive/'bridges/2026-12-12.json.gz',{'previousCommit':first,'currentCommit':'upstream',
                'registered':['archive.ch'],'deregistered':[]})
            write_json(archive/'bridges/2026-12-13.json.gz',{'previousCommit':'upstream','currentCommit':last,
                'registered':[],'deregistered':['archive.ch']})
            with contextlib.redirect_stdout(io.StringIO()):analyzer.build()
            rows=read_json(root/'site/data/summary.json')
            self.assertEqual([r['date'] for r in rows],['2026-12-11','2026-12-12','2026-12-13'])
            self.assertEqual([r['total'] for r in rows],[2,2,2])
            self.assertEqual(rows[1]['source'],'antoinet/chzone')
            self.assertFalse(rows[1]['quality']['intervalValid'])
            self.assertFalse(rows[2]['quality']['intervalValid'])
            for day,added,removed in [('12','archive.ch','stale.ch'),('13','new.ch','archive.ch')]:
                events=read_json(root/f'site/data/days/2026-12-{day}.json')
                self.assertEqual(events['registered'],[added])
                self.assertEqual(events['deregistered'],[removed])

    def test_returns_first_seen_and_ns_sets_over_multiple_cycles(self):
        import os,subprocess,contextlib,io
        spec=importlib.util.spec_from_file_location('analyzer',pathlib.Path(__file__).resolve().parents[1]/'build-observatory.py');analyzer=importlib.util.module_from_spec(spec);spec.loader.exec_module(analyzer)
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td);analyzer.ROOT=root
            def git(*args,env=None):return subprocess.check_output(['git',*args],cwd=root,env=env,stderr=subprocess.PIPE)
            git('init');git('config','user.email','test@example.invalid');git('config','user.name','Observation test')
            (root/'scripts').mkdir();(root/'scripts/quality-overrides.json').write_text('{}')
            for i,names in enumerate([['alpha.ch','beta.ch'],['beta.ch','gamma.ch'],['alpha.ch','beta.ch','gamma.ch'],['beta.ch','gamma.ch'],['alpha.ch','beta.ch','gamma.ch']],1):
                (root/'ch').mkdir(exist_ok=True);(root/'ch/snapshot.txt').write_text('\n'.join(names)+'\n');git('add','ch');env=dict(os.environ,GIT_AUTHOR_DATE=f'2026-01-{i:02}T01:00:00Z',GIT_COMMITTER_DATE=f'2026-01-{i:02}T01:00:00Z');git('commit','-m','snapshot',env=env)
            write_json(root/'ns/latest.json',{'baselineAt':'2026-01-01T01:00:00Z','capturedAt':'2026-01-05T01:00:00Z','serial':'5','count':3})
            expected=[]
            for day,before,after,kind in [(2,['ns1.old.net'],None,'removed'),(3,None,['ns1.new.net'],'added'),(4,['ns1.new.net'],None,'removed'),(5,None,['ns1.new.net'],'added')]:
                at=f'2026-01-{day:02}T01:00:00Z';path=root/'ns/events'/f'{day}.json.gz'
                records=[{'domain':'alpha.ch','before':before,'after':after,'kind':kind,'at':at}]
                metadata={'serial':str(day),'capturedAt':at}
                if day==3:
                    records.append({'domain':'beta.ch','kind':'dnssec','at':at,'dsBefore':None,'dsAfter':[[12345,13,2,'ABCD']]})
                    with patch('event_parts.MAX_RECORDS',1):write_events(path,records,metadata=metadata)
                else:
                    write_json(path,{**metadata,'changes':records})
                expected.extend({**event,'serial':str(day)} for event in records)
            with contextlib.redirect_stdout(io.StringIO()), patch('event_parts.MAX_RECORDS',1):analyzer.build()
            summary=read_json(root/'site/data/lifecycle/summary.json');episodes=read_json(root/'site/data/lifecycle/returns.json.gz')
            self.assertEqual(summary['baselineCount'],2);self.assertEqual(summary['firstSeenCount'],1);self.assertEqual(summary['returnCount'],2);self.assertEqual(summary['reliableReturnCount'],2)
            self.assertEqual([ep['returnNumber'] for ep in episodes],[1,2]);self.assertEqual([ep['nsStatus'] for ep in episodes],['replaced','unchanged'])
            self.assertEqual(episodes[0]['observedDays'],1);self.assertEqual(episodes[0]['minDays'],0);self.assertEqual(episodes[0]['maxDays'],2)
            all_path=root/'site/data/lifecycle/ns-changes.json.gz'
            day_path=root/'site/data/ns-days/2026-01-03.json.gz'
            self.assertEqual(summary['nsChanges'],len(expected))
            self.assertEqual(list(iter_events(all_path,read_json(all_path))),expected)
            self.assertEqual(list(iter_events(day_path,read_json(day_path))),expected[1:3])

if __name__=='__main__':unittest.main()
