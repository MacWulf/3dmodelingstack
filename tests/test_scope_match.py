"""Deterministic correspondence and fail-closed ambiguity for scoped audits."""
import unittest
from stack3d.engines.blender.scope_match import pair_faces


def face(offset=0.0,uv=.010005000047,material="m"):
    return tuple(((x+offset,y,0.0),(("UV0",(uv,y)),),(0.0,0.0,1.0),(),material)
                 for x,y in ((0.,0.),(1.,0.),(0.,1.)))


def match(old,new):
    return list(pair_faces(old,new,lambda c:c[:4],lambda row:row,
                          prefer=lambda a,b:a[0][4]==b[0][4]))


class ScopeMatchTests(unittest.TestCase):
    def test_numeric_tolerance_and_cyclic_alignment(self):
        a=face(); b=face(3e-7,.010004997253)
        self.assertEqual(len(match([a],[b[1:]+b[:1]])),1)
        with self.assertRaisesRegex(ValueError,"geometry/UV"):
            match([a],[face(0,.02)])
        with self.assertRaisesRegex(ValueError,"geometry/UV"):
            match([a],[tuple(reversed(a))])

    def test_neighbor_bucket_search_and_bijection(self):
        a=face(3e-6); b=face(7e-6)
        self.assertEqual(len(match([a],[b])),1)
        with self.assertRaisesRegex(ValueError,"triangle count"):
            match([a,a],[b])
        self.assertEqual(len(match([a,a],[b,b])),2)

    def test_ambiguous_nearby_matches_fail_closed(self):
        a=face(); b=face(2e-6); c=face(-2e-6)
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            match([a,a],[b,c])
        # An exact geometric/semantic match is stronger than an approximate
        # neighboring face, and remains deterministic for dense geometry.
        self.assertEqual(len(match([a,b],[b,a])),2)
