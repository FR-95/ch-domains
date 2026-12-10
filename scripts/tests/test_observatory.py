import sys,pathlib,unittest,importlib.util,tempfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from zone_core import parse_zone,ns_compare,domain_name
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
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td);zone=root/'zone.txt'
            for serial,ns in [(2026121000,'ns1.a.net.'),(2026121100,'ns1.b.net.')]:
                zone.write_text(f'ch. 1 IN SOA a.nic.ch. hostmaster.nic.ch. {serial} 1 1 1 1\nexample.ch. 1 IN NS {ns}\n')
                capture.capture(zone,root,minimum=1)
            from zone_core import read_json
            current=read_json(root/'ns/current'/(__import__('zone_core').shard('example.ch')+'.json.gz'))
            self.assertEqual(current['example.ch'],['ns1.b.net'])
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

class HistoryReplayTests(unittest.TestCase):
    def test_returns_first_seen_and_ns_sets_over_multiple_cycles(self):
        import os,subprocess,contextlib,io
        from zone_core import write_json,read_json
        spec=importlib.util.spec_from_file_location('analyzer',pathlib.Path(__file__).resolve().parents[1]/'build-observatory.py');analyzer=importlib.util.module_from_spec(spec);spec.loader.exec_module(analyzer)
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td);analyzer.ROOT=root
            def git(*args,env=None):return subprocess.check_output(['git',*args],cwd=root,env=env,stderr=subprocess.PIPE)
            git('init');git('config','user.email','test@example.invalid');git('config','user.name','Observation test')
            (root/'scripts').mkdir();(root/'scripts/quality-overrides.json').write_text('{}')
            for i,names in enumerate([['alpha.ch','beta.ch'],['beta.ch','gamma.ch'],['alpha.ch','beta.ch','gamma.ch'],['beta.ch','gamma.ch'],['alpha.ch','beta.ch','gamma.ch']],1):
                (root/'ch').mkdir(exist_ok=True);(root/'ch/snapshot.txt').write_text('\n'.join(names)+'\n');git('add','ch');env=dict(os.environ,GIT_AUTHOR_DATE=f'2026-01-{i:02}T01:00:00Z',GIT_COMMITTER_DATE=f'2026-01-{i:02}T01:00:00Z');git('commit','-m','snapshot',env=env)
            write_json(root/'ns/latest.json',{'baselineAt':'2026-01-01T01:00:00Z','capturedAt':'2026-01-05T01:00:00Z','serial':'5','count':3})
            for day,before,after,kind in [(2,['ns1.old.net'],None,'removed'),(3,None,['ns1.new.net'],'added'),(4,['ns1.new.net'],None,'removed'),(5,None,['ns1.new.net'],'added')]:
                at=f'2026-01-{day:02}T01:00:00Z';write_json(root/'ns/events'/f'{day}.json.gz',{'serial':str(day),'capturedAt':at,'changes':[{'domain':'alpha.ch','before':before,'after':after,'kind':kind,'at':at}]})
            with contextlib.redirect_stdout(io.StringIO()):analyzer.build()
            summary=read_json(root/'site/data/lifecycle/summary.json');episodes=read_json(root/'site/data/lifecycle/returns.json.gz')
            self.assertEqual(summary['baselineCount'],2);self.assertEqual(summary['firstSeenCount'],1);self.assertEqual(summary['returnCount'],2);self.assertEqual(summary['reliableReturnCount'],2)
            self.assertEqual([ep['returnNumber'] for ep in episodes],[1,2]);self.assertEqual([ep['nsStatus'] for ep in episodes],['replaced','unchanged'])
            self.assertEqual(episodes[0]['observedDays'],1);self.assertEqual(episodes[0]['minDays'],0);self.assertEqual(episodes[0]['maxDays'],2)

if __name__=='__main__':unittest.main()
