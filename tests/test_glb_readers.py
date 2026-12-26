"""Characterize shared header decoding and the distinct reader policies."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from stack3d.adapters.pixelartistry.graph_compile import glb_triangle_count
from stack3d.quality.glb_data import BinaryGLB, glb_document, parse_glb_header
from stack3d.quality.export_quality import glb_document as legacy_document


class GLBReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.doc = {'meshes':[{'primitives':[{'attributes':{'POSITION':0}},
                                            {'indices':1,'attributes':{'POSITION':0}}]}],
                    'accessors':[{'count':3},{'count':6}],
                    'nodes':[{'mesh':0},{'mesh':0}], 'buffers':[{'byteLength':4}]}

    def write(self, *, bin_payload=None, declared_extra=0):
        payload = json.dumps(self.doc).encode()
        payload += b' ' * (-len(payload) % 4)
        tail = b'' if bin_payload is None else struct.pack('<I4s',len(bin_payload),b'BIN\0') + bin_payload
        header = struct.pack('<4sIII4s',b'glTF',2,20+len(payload)+len(tail)+declared_extra,len(payload), b'JSON')
        path = self.root/'asset.glb'
        path.write_bytes(header+payload+tail)
        return path

    def test_header_and_json_only(self):
        path = self.write()
        total,length = parse_glb_header(path.read_bytes()[:20])
        self.assertEqual(total, length + 20)
        self.assertEqual(glb_document(path), self.doc)
        self.assertIs(legacy_document,glb_document)
        self.assertEqual(glb_triangle_count(path),3)  # definitions, not two scene instances
        with self.assertRaises(ValueError):
            BinaryGLB(path)

    def test_binary_and_strict_length(self):
        path = self.write(bin_payload=b'1234')
        self.assertEqual(BinaryGLB(path).doc,self.doc)
        path = self.write(declared_extra=8)
        with self.assertRaisesRegex(ValueError,'invalid GLB header'):
            glb_document(path)
        with self.assertRaises(ValueError):
            BinaryGLB(path)
        # Preserve the adapter's JSON-only budget reader policy, not stricter QA.
        self.assertEqual(glb_triangle_count(path),3)

    def test_bad_header(self):
        for header in (b'', b'X'*20):
            with self.assertRaises(ValueError):
                parse_glb_header(header)

    def test_standalone_adapter_and_blender_reader(self):
        path=self.write()
        graph = Path(__import__('stack3d.adapters.pixelartistry.graph_compile',fromlist=['']).__file__)
        quality = Path(__import__('stack3d.quality.glb_data',fromlist=['']).__file__).parent
        for folder, action in ((graph.parent,'from graph_compile import glb_triangle_count; assert glb_triangle_count(sys.argv[1])==3'),
                               (quality,'from export_quality import glb_document; assert glb_document(sys.argv[1])["meshes"]')):
            result=subprocess.run([sys.executable,'-I','-c',f'import sys; sys.path.insert(0,{str(folder)!r}); '+action,str(path)],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_joint_morph_trial_keeps_unrelated_binary_bytes(self):
        from test_glb_preservation import fixture
        source = self.root / 'morph.glb'
        output = self.root / 'muted.glb'
        fixture(source)
        original = source.read_bytes()
        glb = BinaryGLB(source)
        channel = glb.doc['animations'][0]['channels'][0]
        accessor = glb.doc['animations'][0]['samplers'][channel['sampler']]['output']
        changed_offset, fmt = glb.location(accessor, 3)  # second key, selected second morph
        quality = Path(__import__('stack3d.quality.glb_data',fromlist=['']).__file__).parent
        result = subprocess.run([sys.executable,'-I','-c',
            f'import sys; sys.path.insert(0,{str(quality)!r}); from pathlib import Path; '
            'from joint_morph import mute_trial; mute_trial(Path(sys.argv[1]), Path(sys.argv[2]), '
            '{"mesh":"A","attenuate_morph":"Smile","clip":"test"})',str(source),str(output)],
            capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(source.read_bytes(),original)
        expected = bytearray(original)
        struct.pack_into(fmt,expected,changed_offset,0.)
        self.assertEqual(output.read_bytes(),expected)

    def test_standalone_generator_readers(self):
        path = self.write(bin_payload=b'1234')
        adapter = Path(__import__('stack3d.adapters.trellis2',fromlist=['']).__file__).parent
        # Any separately provisioned interpreter can read headers without the
        # Stack3D package on its Python path or loading either inference model.
        cmd = f'import sys; sys.path.insert(0,{str(adapter)!r}); import trellis2, triposr; assert trellis2.read_glb(sys.argv[1],False)["meshes"]'
        result=subprocess.run([sys.executable,'-I','-c',cmd,str(path)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
