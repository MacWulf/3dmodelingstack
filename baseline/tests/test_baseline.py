import importlib.util
import json
import re
import struct
import tempfile
import unittest
from pathlib import Path
w=Path(__file__).resolve().parents[1]
def load(rel):
    return json.loads((w/rel).read_text(encoding='utf-8-sig'))
def module(name, filename):
    m=importlib.util.spec_from_file_location(name,w/'runtime'/filename)
    out=importlib.util.module_from_spec(m);m.loader.exec_module(out);return out
class BaselineTests(unittest.TestCase):
    def test_source_pins(self):
        manifest=load('sources.json')
        for name in ('ComfyUI','PixelArtistry-Split-Character','PixelArtistry-Animated-Characters','UniRig','CuMeshWheel'):
            self.assertRegex(manifest[name][1],r'^[0-9a-f]{40}$')
        for x in manifest['nodes'].values():self.assertRegex(x[1],r'^[0-9a-f]{40}$')
    def test_model_integrity_manifest(self):
        m=load('models.json')
        self.assertEqual(len(m),15)
        for path,entry in m.items():
            self.assertRegex(entry['sha256'],r'^[0-9a-f]{64}$')
            self.assertNotIn('..',Path(path).parts)
            if entry['source'].startswith('https:'):self.assertRegex(entry['source'],r'/resolve/[0-9a-f]{40}/')
    def test_retarget_fixture_contract(self):
        m=load('examples/penguin-walk-map.json')['map']
        c=load('examples/quaternius-walk-in-place.json')
        self.assertEqual(c['fps'],24)
        self.assertEqual(len(c['frames']),33)
        self.assertGreater(len(m),15)
        for i,k in enumerate(c['frames']):
            self.assertEqual(i,k['frame'])
            for n in m.values():self.assertEqual(len(k['rotations'][n]),4)
    def test_split_crops_against_png_dimensions(self):
        data=(w/'examples/penguin-reference.png').read_bytes()
        width,height=struct.unpack('>II',data[16:24])
        self.assertEqual((width,height),(1024,1536))
        crop=load('examples/penguin-split.json')['head']['crop']
        self.assertLessEqual(crop['x']+crop['width'],width)
        self.assertLessEqual(crop['y']+crop['height'],height)
    def test_split_prunes_inactive_parts(self):
        q=module('baseline_split','split.py')
        def node(t,**p):return {'class_type':t,'inputs':p}
        g={'1':node('LoadImage',image='a.png'),
           '2':node('TextEncodeQwenImage21',prompt='A',image=['1',0]),
           '3':node('ImageCrop',image=['1',0],x=0,y=0,width=2,height=2),
           '4':node('TextEncodeQwenImage21',image=['3',0],prompt='B'),
           '5':node('SaveImage',images=['2',0],filename_prefix='split_parts/body'),
           '6':node('SaveImage',images=['4',0],filename_prefix='split_parts/head'),
           '7':node('SaveImage',images=['4',0],filename_prefix='split_parts/leg')}
        x=q.configure_split(g,{'body':{'prompt':'new body'},'head':{'prompt':'new head','crop':{'x':10,'y':20,'width':30,'height':40}}})
        self.assertEqual(set(x),set('123456'))
        self.assertEqual(x['3']['inputs']['y'],20)
        self.assertEqual(x['4']['inputs']['prompt'],'new head')
if __name__=='__main__':unittest.main()
