"""Optional CGAL subprocess; normalize the input in the caller, preserve output scale."""
from pathlib import Path
import sys
import numpy as np
import psutil


def main():
    p = psutil.Process()
    p.cpu_affinity(p.cpu_affinity()[:8])
    if sys.platform == "win32":
        p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    from CGAL.CGAL_Alpha_wrap_3 import alpha_wrap_3, Point_3_Vector, Polygon_Vector, Int_Vector
    from CGAL.CGAL_Kernel import Point_3
    from CGAL.CGAL_Polyhedron_3 import Polyhedron_3
    import pymeshlab as ml
    import trimesh
    folder, target = Path(sys.argv[1]), int(sys.argv[2])
    with np.load(folder / "in.npz", allow_pickle=False) as data:
        v, f = data['v'], data['f']
    pts, polys = Point_3_Vector(), Polygon_Vector()
    pts.reserve(len(v)); polys.reserve(len(f))
    for x, y, z in v.tolist(): pts.append(Point_3(x, y, z))
    for face in f.tolist(): polys.append(Int_Vector(face))
    mesh = Polyhedron_3()
    alpha_wrap_3(pts, polys, .004, .0007, mesh)
    mesh.write_to_file(str(folder / "wrap.off"), 9)
    dense = trimesh.load(folder / "wrap.off", force="mesh", process=False)
    hv, hf = np.asarray(dense.vertices), np.asarray(dense.faces)
    lv, lf = hv, hf
    if len(hf) > target:
        ms = ml.MeshSet(); ms.add_mesh(ml.Mesh(vertex_matrix=hv, face_matrix=hf))
        ms.meshing_decimation_quadric_edge_collapse(targetfacenum=target, preserveboundary=True, preservenormal=True, preservetopology=True, optimalplacement=True, autoclean=True)
        lv, lf = ms.current_mesh().vertex_matrix(), ms.current_mesh().face_matrix()
    np.savez(folder / "out.npz", hv=hv, hf=hf, lv=lv, lf=lf)


if __name__ == "__main__": main()
