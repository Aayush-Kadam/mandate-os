import unittest,tempfile,json,threading
from pathlib import Path
from command_center import Center,RequestError
class M6Integration(unittest.TestCase):
 def setUp(self):self.temp=tempfile.TemporaryDirectory();self.c=Center(self.temp.name)
 def tearDown(self):self.temp.cleanup()
 def test_flagship_actual_path(self):
  f=self.c.flagship();self.assertEqual(f['blocked']['reason'],'RISK_ISSUER_CONCENTRATION');self.assertEqual(f['before']['summary'],f['after_block']['summary']);self.assertEqual(f['permitted']['status'],'COMMITTED');self.assertEqual(f['after']['summary']['total_cash'],'92000');self.assertEqual(f['verification']['verdict'],'VERIFIED');self.assertEqual(f['verification']['fills'],1)
 def test_retry(self):
  d={'id':'RETRY','quantity':80,'side':'BUY','mode':'submit'};a=self.c.submit(d);b=self.c.submit(d);self.assertEqual(a['result'],b['result']);self.assertEqual(sum(e['kind']=='FILL' for e in b['snapshot']['portfolio']['events']),1)
 def test_reserved_cancel(self):
  d={'id':'PENDING','quantity':10,'side':'BUY','mode':'reserve'};r=self.c.submit(d);self.assertEqual(r['result']['status'],'RESERVED');self.assertEqual(r['snapshot']['summary']['reserved_cash'],'1000');d['mode']='cancel';self.assertEqual(self.c.submit(d)['result']['status'],'CANCELLED')
 def test_revoked(self):self.assertEqual(self.c.revoked()['result']['reason'],'MANDATE_REVOKED')
 def test_reset_retains(self):
  old=self.c.active()['id'];self.c.reset();self.assertTrue((self.c.storage/old/'portfolio.sqlite').is_file());self.assertNotEqual(old,self.c.active()['id'])
 def test_restart(self):
  self.c.submit({'id':'KEEP','quantity':80,'side':'BUY','mode':'submit'});self.assertEqual(Center(self.temp.name).snapshot()['summary']['total_cash'],'92000')
 def test_reject_override(self):
  for key in ['issuer_id','price','db','key','market']:
   with self.assertRaises(RequestError):self.c.submit({'id':'X','quantity':80,'side':'BUY','mode':'submit',key:'EVIL'})
 def test_invalid_parameters(self):
  for quantity in [True,1.5,-1,0,10001,'80']:
   with self.assertRaises(RequestError):self.c.submit({'id':'X','quantity':quantity,'side':'BUY','mode':'submit'})
 def test_no_signing_route(self):
  for route in ['approve','sign','revoke','execute','shell','read-file']:
   with self.assertRaises(RequestError):self.c.dispatch('POST','/api/'+route,{})
 def test_path_rejection(self):
  for id in ['../','C:/Users','demo-../../key','historical-native/../../']:
   with self.assertRaises(RequestError):self.c.directory(id)
 def test_legacy(self):self.assertEqual(self.c.legacy()['verification']['verdict'],'INCOMPLETE_EVIDENCE')
 def test_draft_no_authority(self):
  before=self.c.snapshot()['mandates'];draft=before[0]['payload'];r=self.c.dispatch('POST','/api/draft',{'draft':draft});self.assertEqual(r['status'],'VALID_DRAFT');self.assertEqual(before,self.c.snapshot()['mandates'])
 def test_evidence_stale(self):
  f=self.c.flagship();self.c.submit({'id':'NEW','quantity':1,'side':'SELL','mode':'submit'});self.assertEqual(self.c.snapshot()['verification']['verdict'],'UNVERIFIED');self.assertEqual(self.c.detail(f['id'])['verification']['verdict'],'UNVERIFIED')
 def test_verify_never_recaptures_tampered_export(self):
  f=self.c.flagship();file=self.c.storage/f['id']/'bundle.json';b=json.loads(file.read_text());b['records'][0]['body']['time']='2026-11-04T12:00:01Z';file.write_text(json.dumps(b));before=file.read_bytes();result=self.c.dispatch('POST','/api/verify',{'id':f['id']});self.assertEqual(result['verdict'],'INVALID_HASH_CHAIN');self.assertEqual(before,file.read_bytes())
 def test_capture_explicit_retains_old(self):
  f=self.c.flagship();self.c.dispatch('POST','/api/capture',{'id':f['id']});self.assertTrue(list((self.c.storage/f['id']/'captures').glob('*/bundle.json')))
 def test_all_families(self):self.assertEqual(len({s['attack_family'] for s in self.c.corpus if s['kind']=='attack'}),12)
 def test_parallel_retry(self):
  data={'id':'PARALLEL','quantity':80,'side':'BUY','mode':'submit'};errors=[]
  def run():
   try:self.c.dispatch('POST','/api/order',data)
   except Exception as e:errors.append(str(e))
  workers=[threading.Thread(target=run) for _ in range(4)]
  for t in workers:t.start()
  for t in workers:t.join()
  self.assertFalse(errors);self.assertEqual(sum(e['kind']=='FILL' for e in self.c.snapshot()['portfolio']['events']),1)
if __name__=='__main__':unittest.main()
