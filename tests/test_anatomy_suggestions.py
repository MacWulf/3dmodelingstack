from __future__ import annotations

import math
import unittest

from stack3d.engines.blender.anatomy_suggestions import suggest


def fixture(angle=0, prefix="arbitrary"):
    z={"pelvis":(None,(0,0,.50)), "spine_01":("pelvis",(0,0,.54)),
       "spine_02":("spine_01",(0,0,.60)), "spine_03":("spine_02",(0,0,.67)),
       "neck_01":("spine_03",(0,0,.77)), "Head":("neck_01",(0,0,.83))}
    for side, sign in (("l",1),("r",-1)):
        parent, chain = "pelvis", [("thigh",.065,0,.46),("calf",.069,.01,.23),
                                    ("foot",.070,.03,.07),("ball",.072,-.055,.025)]
        for name,x,y,h in chain:
            z[name+"_"+side]=(parent,(sign*x,y,h))
            parent=name+"_"+side
        parent, chain = "spine_03", [("clavicle",.037,0,.72),("upperarm",.084,0,.70),
                                    ("lowerarm",.142,.02,.57),("hand",.203,.01,.45)]
        for name,x,y,h in chain:
            z[name+"_"+side]=(parent,(sign*x,y,h))
            parent=name+"_"+side
    def rotate(p):
        x,y,h=p
        return (math.cos(angle)*x-math.sin(angle)*y,math.sin(angle)*x+math.cos(angle)*y,h)
    anonymized={n:f"{prefix}_{i}" for i,n in enumerate(z)}
    bones=[(anonymized[n],anonymized.get(parent),rotate(p)) for n,(parent,p) in z.items()]
    verts=[]; tris=[]; count=12
    for level,radius in ((0,.12),(.72,.12),(.76,.045),(.85,.045),(.9,.10),(1,.10)):
        verts.extend(rotate((radius*math.cos(j*2*math.pi/count),
                             radius*math.sin(j*2*math.pi/count),level)) for j in range(count))
    for k in range(len(verts)//count-1):
        for j in range(count):
            a=k*count+j;b=k*count+(j+1)%count;c=a+count;d=b+count
            tris.extend(((a,b,c),(b,d,c)))
    return bones,verts,tris,{v:k for k,v in anonymized.items()}


class TestAnatomySuggestions(unittest.TestCase):
    def test_biped_mapping_not_dependent_on_identifiers_orientation_or_list_order(self):
        for angle in (0,.81,-1.7, math.pi):
            bones,verts,tris,expected=fixture(angle,f"arbitrary{angle}")
            out=suggest(bones[::-1],verts,tris)
            self.assertEqual(out["bone_map"]["value"]["map"],expected)
            self.assertEqual(out["plane"]["status"],"candidate")
            self.assertTrue(.77<out["plane"]["value"]["point"][2]<.83)

    def test_two_toes_that_do_not_agree_do_not_choose_a_left_side(self):
        bones,verts,tris,mapping=fixture()
        idx=next(i for i,row in enumerate(bones) if mapping[row[0]]=="ball_l")
        n,p,coords=bones[idx]
        bones[idx]=(n,p,(coords[0],.09,coords[2]))
        out=suggest(bones,verts,tris)
        self.assertEqual(out["bone_map"]["status"],"review")
        self.assertIsNone(out["bone_map"]["value"])
        self.assertIsNone(out["plane"]["value"])

    def test_multibranch_or_non_biped_rig_abstains(self):
        bones,verts,tris,mapping=fixture()
        bones.append(("third_leg",next(k for k,v in mapping.items() if v=="pelvis"),(0,.15,.4)))
        out=suggest(bones,verts,tris)
        self.assertEqual(out["bone_map"]["status"],"review")
        self.assertEqual(out["plane"]["status"],"review")

    def test_disconnected_neck_cross_sections_abstain_without_losing_valid_bone_map(self):
        bones,verts,tris,mapping=fixture()
        size=len(verts)
        verts.extend([(x+.14,y,z) for x,y,z in verts[:]])
        tris.extend(tuple(i+size for i in t) for t in tris[:])
        out=suggest(bones,verts,tris)
        self.assertEqual(out["bone_map"]["status"],"candidate")
        self.assertEqual(out["plane"]["status"],"review")
        self.assertIsNone(out["plane"]["value"])

    def test_open_neck_or_shape_keys_abstains_only_at_cut(self):
        bones,verts,tris,mapping=fixture()
        for result in (suggest(bones,verts,[t for t in tris if 36 not in t]),
                       suggest(bones,verts,tris,mesh_reason="Shape keys need review")):
            self.assertEqual(result["bone_map"]["status"],"candidate")
            self.assertIsNone(result["plane"]["value"])


if __name__=="__main__":
    unittest.main()
