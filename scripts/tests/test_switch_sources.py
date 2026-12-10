import sys,pathlib,tempfile,unittest,importlib.util,json,gzip,subprocess
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from zone_core import parse_zone_details
spec=importlib.util.spec_from_file_location('switch_sync',pathlib.Path(__file__).resolve().parents[1]/'sync-switch.py');sync=importlib.util.module_from_spec(spec);spec.loader.exec_module(sync)
class SourceTests(unittest.TestCase):
 def test_historical_dates_and_denominators_remain_separate(self):
  stock=sync.parse_series(b'DATUM,Total Domain-Namen\n15.11.1999,163587\n','stock');self.assertEqual(stock['rows'][0]['date'],'1999-11-15')
  ds=sync.parse_series(b'Monat,DNSSEC\n01.03.10,31\n','dnssec');self.assertEqual(ds['rows'][0]['date'],'2010-03-01')
  share=sync.parse_series(b'Monat,Percent\n01.03.2010,0.0\n','dnssecShare');self.assertEqual(share['unit'],'percent')
 def test_top1000_floating_counts_and_method_break(self):
  raw=('domainname,nr_asn\n'+''.join(f'domain{i}.ch,{1000-i}.0\n' for i in range(1000))).encode();r=sync.parse_top(raw,'2020-01');self.assertEqual(len(r['rows']),1000);self.assertEqual(r['rows'][0]['value'],1000);self.assertEqual(r['rows'][0]['rank'],1);self.assertEqual(r['metric'],'distinct-AS');self.assertEqual(sync.parse_top(raw,'2017-07')['metric'],'distinct-resolvers')
 def test_health_footer_is_not_an_individual_probe(self):
  with tempfile.TemporaryDirectory() as td:
   p=pathlib.Path(td)/'health-20261210.jsonl.gz';records=[{'type':'HEADER','start':'x'},{'type':'SCAN_DOMAIN','domain':'example.ch.','testresults':[{'identifier':'DOMAIN-DNSSEC','success':False,'errorcode':'ERR_VALIDATION'}]},{'type':'FOOTER','domain_dnssec_total':1000,'domain_dnssec_failed':1}]
   with gzip.open(p,'wt') as f:f.write('\n'.join(json.dumps(x) for x in records)+'\n')
   summary,details=sync.parse_health(p);self.assertEqual(summary['records'],1);self.assertEqual(len(details),1);self.assertEqual(summary['footer']['domain_dnssec_total'],1000);self.assertEqual(summary['tests'][0]['passed'],0);self.assertEqual(summary['tests'][0]['failed'],1)
 def test_ds_and_glue_are_retained_as_their_own_types(self):
  ns,serial,ds,glue,soa=parse_zone_details(['ch. 1 IN SOA a.nic.ch. hostmaster.nic.ch. 2026121001 1 1 1 1','example.ch. 1 IN NS ns1.example.ch.','example.ch. 1 IN DS 12345 13 2 ABCDEF','ns1.example.ch. 1 IN A 192.0.2.10','ns1.example.ch. 1 IN AAAA 2001:db8::10'])
  self.assertEqual(ds['example.ch'][0],(12345,13,2,'ABCDEF'));self.assertEqual(glue['ns1.example.ch'],['192.0.2.10','2001:db8::10']);self.assertEqual(ns['example.ch'],['ns1.example.ch']);self.assertEqual(serial,'2026121001')
 def test_literal_chart_extraction_does_not_mix_series(self):
  text="series:[{name:'Halter-Typ',data:[['Firma',62.2],['Privatperson',37.8]]},{name:'Herkunft',data:[['Schweiz',85.6],['Ausland',14.4]]}]"
  groups=sync.extract_aggregate('holders',text)['groups'];self.assertEqual(len(groups),2);self.assertEqual(len(groups[0]['rows']),2);self.assertEqual(groups[1]['rows'][0]['name'],'Schweiz')
 def test_sorted_comparison_preserves_real_endpoint_changes(self):
  root=pathlib.Path(__file__).resolve().parents[1]
  with tempfile.TemporaryDirectory() as td:
   td=pathlib.Path(td);exe=td/'diff';subprocess.run(['g++','-O2','-std=c++17',str(root/'sorted-diff.cpp'),'-o',str(exe)],check=True)
   (td/'a').write_text('a.ch.\nb.ch.\nz.ch.\n');(td/'b').write_text('a.ch.\nc.ch.\nz.ch.\n')
   out=subprocess.check_output([str(exe),str(td/'a'),str(td/'b')]).decode();self.assertEqual(out,'-b.ch.\n+c.ch.\n')
