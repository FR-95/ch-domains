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
            root=pathlib.Path(td);(root/'ch').mkdir();old=root/'ch/old.txt';old.write_text('example.ch\n');zone=root/'zone';zone.write_text(';; Transfer failed.\n')
            with self.assertRaises(ValueError):capture.capture(zone,root,minimum=1)
            self.assertEqual(old.read_text(),'example.ch\n');self.assertFalse((root/'ns').exists())
    def test_valid_capture_and_ns_replacement(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td);zone=root/'zone'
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
if __name__=='__main__':unittest.main()
