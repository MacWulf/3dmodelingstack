"""Shared, tolerance based correspondence of oriented triangles.

Spatial buckets only narrow the search; actual corners must match within
explicit tolerances. Cyclic rotations are equivalent, reversed winding is not.
No nearest-face guessing: genuine ambiguity fails closed.
"""
from collections import defaultdict
from itertools import product
import math

POSITION_TOLERANCE = 1e-5
UV_TOLERANCE = 1e-6
NORMAL_TOLERANCE = 2e-4
COLOR_TOLERANCE = 2e-5
NEIGHBORS = tuple(product((-1,0,1), repeat=3))


def close(a, b, tolerance):
    if a is None or b is None:
        return a is b
    return len(a)==len(b) and all(abs(x-y)<=tolerance for x,y in zip(a,b))


def named_close(a,b,tolerance):
    return len(a)==len(b) and all(k==j and close(v,w,tolerance) for (k,v),(j,w) in zip(a,b))


def corner_equal(a,b):
    pos,uv,normal,color=a
    p,u,n,c=b
    return (close(pos,p,POSITION_TOLERANCE) and named_close(uv,u,UV_TOLERANCE)
            and close(normal,n,NORMAL_TOLERANCE) and named_close(color,c,COLOR_TOLERANCE))


def bucket(corners):
    return tuple(math.floor(sum(c[0][i] for c in corners)/(3*POSITION_TOLERANCE)) for i in range(3))


def orientation(corners, *, allow_degenerate=False):
    """Independent geometric winding, not possibly authored shading normals.

    Scale the edges first so area is judged relative to triangle size. Reject
    collinear or numerically unprovable triangles rather than accepting an
    arbitrary correspondence solely because corners fall within tolerances.
    """
    a,b,c=(row[0] for row in corners)
    u=tuple(y-x for x,y in zip(a,b)); v=tuple(y-x for x,y in zip(a,c))
    scale=max(abs(x) for x in (*u,*v))
    # Existing sub-tolerance slivers can survive an animation-only round trip.
    # Patch transfer still requires provable orientation for every face.
    if allow_degenerate and scale == 0:
        return None
    if not math.isfinite(scale) or scale==0:
        raise ValueError("Degenerate or unprovable outside triangle orientation; expand repair scope or regenerate")
    u=tuple(x/scale for x in u); v=tuple(x/scale for x in v)
    cross=(u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0])
    norm=math.hypot(*cross)
    if allow_degenerate and norm * scale <= POSITION_TOLERANCE:
        return None
    if not math.isfinite(norm) or norm<=1e-12:
        raise ValueError("Degenerate or unprovable outside triangle orientation; expand repair scope or regenerate")
    return tuple(x/norm for x in cross)


def pair_faces(old,new,corner_key,signature,*,prefer=None,source_signature=None,allow_degenerate=False):
    """Yield source, aligned candidate and original candidate face.

    Row shape is caller-defined. A duplicate may be matched only where
    semantics are identical or one uniquely matching candidate is identified
    by prefer. Source ambiguity during transfer is rejected instead of guessed.
    """
    if len(old)!=len(new):
        raise ValueError("Outside triangle count changed")
    old_keys=[tuple(corner_key(c) for c in row) for row in old]
    new_keys=[tuple(corner_key(c) for c in row) for row in new]
    old_orientations=[orientation(row, allow_degenerate=allow_degenerate) for row in old_keys]
    new_orientations=[orientation(row, allow_degenerate=allow_degenerate) for row in new_keys]
    bins=defaultdict(list); old_bins=defaultdict(list)
    for i,keys in enumerate(new_keys): bins[bucket(keys)].append(i)
    if source_signature:
        for i,keys in enumerate(old_keys): old_bins[bucket(keys)].append(i)
    used=set()
    def nearby(keys,lookup):
        base=bucket(keys)
        for delta in NEIGHBORS:
            yield from lookup.get(tuple(x+y for x,y in zip(base,delta)),())
    def offsets(left,right,left_direction,right_direction):
        if left_direction is None or right_direction is None:
            if left_direction is not right_direction:
                return []
        elif math.fsum(x*y for x,y in zip(left_direction,right_direction))<=1e-12:
            return []
        return [k for k in range(3) if all(corner_equal(a,right[(j+k)%3]) for j,a in enumerate(left))]
    for i,row in enumerate(old):
        keys=old_keys[i]; matches=[]
        for j in nearby(keys,bins):
            if j in used: continue
            for k in offsets(keys,new_keys[j],old_orientations[i],new_orientations[j]):
                aligned=new[j][k:]+new[j][:k]
                matches.append((j,aligned))
        if not matches:
            raise ValueError("Outside oriented geometry/UV/normal/color changed")
        if len(matches)>1:
            # Exact corner semantics are stronger evidence than a nearby
            # tolerance match (common in dense meshes with tiny triangles).
            exact=[m for m in matches if tuple(corner_key(c) for c in m[1])==keys]
            if exact:
                matches=exact
        if len(matches)>1:
            if source_signature:
                for j in nearby(keys,old_bins):
                    for k in offsets(keys,old_keys[j],old_orientations[i],old_orientations[j]):
                        aligned=old[j][k:]+old[j][:k]
                        if source_signature(row)!=source_signature(aligned):
                            raise ValueError("Ambiguous source faces cannot be transferred")
            if prefer:
                preferred=[m for m in matches if prefer(row,m[1])]
                if preferred: matches=preferred
            if len(matches)>1:
                first=signature(matches[0][1])
                if any(signature(m[1])!=first for m in matches[1:]):
                    raise ValueError("Ambiguous outside face correspondence")
        j,aligned=matches[0]; used.add(j)
        yield row,aligned,new[j]
