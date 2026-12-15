import base64,json,io,os,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from rpe_service import gateway as g, rpe_completion as c

ENV={"RPE_SUPABASE_URL":"https://abcdefghijabcdefghij.supabase.co", "RPE_SUPABASE_ANON_KEY":"fixture", "RPE_OWNER_IDS":"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"}
TOKEN="Bearer "+"a"*36

def image(color,size):
    data=io.BytesIO(); Image.new("RGB",size,color).save(data,"PNG")
    return base64.b64encode(data.getvalue()).decode()

def response(obj):
    class Mock:
        def __enter__(self):return self
        def __exit__(self,*a):return None
        def read(self,*a):return json.dumps(obj).encode()
    return Mock()

class GatewayTests(unittest.TestCase):
    def test_failclosed(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(g.RouteError) as blocked:g.check_owner(TOKEN)
            self.assertEqual(blocked.exception.status,503)
        with patch.dict(os.environ,ENV,clear=True),patch.object(g.urllib.request,'build_opener') as auth:
            with self.assertRaises(g.RouteError) as missing:g.check_owner(None)
            self.assertEqual(missing.exception.status,401); auth.assert_not_called()
            auth.return_value.open.return_value=response({'id':'11111111-2222-3333-4444-555555555555'})
            with self.assertRaises(g.RouteError) as unowned:g.check_owner(TOKEN)
            self.assertEqual(unowned.exception.status,403)
            auth.return_value.open.return_value=response({'id':ENV['RPE_OWNER_IDS']})
            self.assertIsNone(g.check_owner(TOKEN))
    def test_real_pixel_path_compare(self):
        artdir=Path(os.getenv('RPE_TEST_ARTWORK_DIR','/nonexistent'))
        a,b=[base64.b64encode(p.read_bytes()).decode() for p in [next(artdir.glob('*7695*')),next(artdir.glob('*8280*'))]] if artdir.is_dir() else (image('pink',(18,24)),image('green',(24,18)))
        with patch.object(g,'check_owner',return_value=None):
            local=g.dispatch('analyze',TOKEN,{'image_base64':a})
            other=g.dispatch('analyze',TOKEN,{'image_base64':b})
            self.assertNotEqual(local['measurements']['width'],other['measurements']['width'])
            self.assertNotEqual(local['prompt'],other['prompt'])
            keep=g.dispatch('compare',TOKEN,{'image_base64':a,'candidate_base64':a})
            changed=g.dispatch('compare',TOKEN,{'image_base64':a,'candidate_base64':b})
            self.assertEqual(keep['exact_rgba_changed_pixels'],0)
            self.assertFalse(changed['exact_match'])
            self.assertFalse(local['route']['release_authority'])
    def test_provider_consent_and_privacy(self):
        with patch.object(g,'check_owner',return_value=None),patch.object(c,'run') as ld:
            a=image('pink',(18,24))
            with self.assertRaises(g.RouteError) as deny:g.dispatch('complete',TOKEN,{'image_base64':a})
            self.assertEqual(deny.exception.status,400);ld.assert_not_called()
            ld.return_value={'prompt':'Draw the pink square.','notes':['Scale unverified']}
            result=g.dispatch('complete',TOKEN,{'image_base64':a,'consent':True})
            self.assertEqual(result['completion']['prompt'],'Draw the pink square.')
        report,_=g.analyze(base64.b64decode(a))
        report['model_analysis']={'prompt':'do not leak'}
        rendered=json.dumps(c.evidence(report))
        self.assertNotIn(report['source_sha256'],rendered)
        self.assertNotIn(a,rendered);self.assertNotIn('do not leak',rendered)
    def test_reject_invalid_completion(self):
        for v in [{'prompt':'***'}, {'prompt':'valid','notes':[],'publish':True}, {'prompt':'valid','notes':[{}]}, {'prompt':'x'*3201,'notes':[]}]:
            with self.assertRaises(g.upstream.Upstream):c.validate(v)
        self.assertEqual(c.validate({'prompt':'Preserve the original composition','notes':[]})['notes'],[])
    def test_completion_routes_with_fake_sdk(self):
        import asyncio
        report,_=g.analyze(base64.b64decode(image('yellow',(6,9))))
        successful=[]
        async def mock(key,user_input):
            successful.append((key,json.loads(user_input)))
            return {'prompt':'Keep small golden rectangle','notes':['Structure only']}
        with patch.dict(os.environ, {"RPE_ALLOW_COMPLETION":"1","LD_SDK_KEY":"fixture","OPENAI_API_KEY":"fixture"},clear=True):
            result=asyncio.run(c.run(report, mock))
        self.assertEqual(successful[0][0],'melodyfire-rpe-completions')
        self.assertFalse(result['release_authority'])
        self.assertIn('measurements',successful[0][1])

if __name__=='__main__':unittest.main()
