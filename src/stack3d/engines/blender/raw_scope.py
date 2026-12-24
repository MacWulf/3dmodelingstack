"""Audit rendering data which Blender's glTF import can discard.

Read actual GLB accessors, not importer output. Transfer only the original
outside-scope tangent basis into internally exported patches; submitted files
are never rewritten to conceal changes. Fail closed on unsupported semantics.
"""
import copy
import json
import math
import re
import struct
from collections import defaultdict
from pathlib import Path
from mathutils import Matrix, Quaternion, Vector
from scope_match import pair_faces

# These core material extensions are understood by the importer and its
# scoped shader audit. Geometry compression, instancing, variants, custom
# attributes and unknown extensions must not pass on importer assumptions.
EXTENSIONS = {"KHR_texture_transform", "KHR_materials_emissive_strength",
              "KHR_materials_clearcoat", "KHR_materials_ior", "KHR_materials_specular",
              "KHR_materials_transmission", "KHR_materials_volume", "KHR_materials_sheen",
              "KHR_materials_anisotropy"}
TANGENT_TOLERANCE = 2e-5


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def supported_extensions(obj):
    if isinstance(obj, dict):
        if "extensions" in obj:
            require(set(obj["extensions"]) <= EXTENSIONS, "Unsupported rendering extension")
        for value in obj.values():
            supported_extensions(value)
    elif isinstance(obj, list):
        for value in obj:
            supported_extensions(value)


def coordinate(v):
    return (v[0], -v[2], v[1])  # glTF Y-up -> Blender Z-up


def native(v):
    return (v[0], v[2], -v[1])


def compact(v):
    return tuple(round(x, 5) for x in v)


def inside(p, bounds):
    return all(lo <= v <= hi for lo, v, hi in zip(bounds[0], p, bounds[1]))


class RawSurface:
    def __init__(self, path):
        self.path = Path(path)
        self.data = bytearray(self.path.read_bytes())
        data = self.data
        require(len(data) >= 28, "Truncated GLB")
        magic, version, total, length, kind = struct.unpack_from("<4sIII4s", data)
        require((magic, version, total, kind) == (b"glTF",2,len(data),b"JSON"), "Invalid GLB")
        require(length % 4 == 0 and 28 + length <= total, "Invalid GLB JSON")
        self.doc = doc = json.loads(data[20:20+length])
        bin_length, kind = struct.unpack_from("<I4s", data, 20+length)
        self.bin = 28+length
        require(kind == b"BIN\0" and self.bin+bin_length == len(data), "Expected one GLB BIN chunk")
        require(len(doc.get("buffers", [])) == 1 and "uri" not in doc["buffers"][0], "Expected embedded geometry")
        require(all("uri" not in image for image in doc.get("images",[])), "Expected embedded textures")
        self.bin_length = doc["buffers"][0]["byteLength"]
        require(0 <= self.bin_length <= bin_length, "Invalid buffer length")
        require(set(doc.get("extensionsUsed", [])) <= EXTENSIONS and set(doc.get("extensionsRequired", [])) <= EXTENSIONS, "Unsupported rendering extension")
        supported_extensions(doc)
        require(not doc.get("skins") and not doc.get("animations"), "Expected a static GLB")
        self.faces = []
        self.face_primitives = {}
        self.primitive_faces = defaultdict(list)
        self._extra_bin = bytearray()
        self._texture_signatures = {}
        nodes = doc.get("nodes", [])
        require(len(doc.get("scenes", []))==1, "Unsupported alternate scenes")
        roots = doc["scenes"][doc.get("scene",0)].get("nodes", [])
        visited = set()
        meshes = []
        def visit(index, parent):
            require(index not in visited, "Ambiguous node hierarchy")
            visited.add(index)
            n = nodes[index]
            require("camera" not in n and "skin" not in n and "weights" not in n, "Unsupported static node")
            if "matrix" in n:
                matrix=Matrix(tuple(n["matrix"][i::4] for i in range(4)))
            else:
                t=Vector(n.get("translation",(0,0,0)))
                x,y,z,w=n.get("rotation",(0,0,0,1))
                q=Quaternion((w,x,y,z))
                matrix=Matrix.LocRotScale(t,q,Vector(n.get("scale",(1,1,1))))
            world=parent @ matrix
            if "mesh" in n:
                meshes.append((doc["meshes"][n["mesh"]],world))
            for i in n.get("children",[]):
                visit(i,world)
        for i in roots:
            visit(i, Matrix.Identity(4))
        require(len(meshes)==1 and len(visited)==len(nodes) and len(doc.get("meshes",[]))==1,"Expected one rendered static mesh without hidden nodes")
        mesh, self.world = meshes[0]
        require(not mesh.get("weights"), "Unsupported morph weights")
        transform=self.world.to_3x3()
        self.has_tangents=False
        self.zero_tangent_vertices=0
        self.mesh=mesh
        for primitive_id,prim in enumerate(mesh["primitives"]):
            require(prim.get("mode",4)==4 and not prim.get("targets"), "Expected triangle primitives without morphs")
            attrs=prim["attributes"]
            require("POSITION" in attrs and all(k in {"POSITION","NORMAL","TANGENT","COLOR_0"} or re.fullmatch(r"TEXCOORD_[0-9]+",k) for k in attrs), "Unsupported rendering attribute")
            # A common tangent transform is well defined under uniform scale
            # and rotation. Do not silently reinterpret sheared/reflected data.
            if "TANGENT" in attrs:
                self.has_tangents=True
                columns=[transform.col[i] for i in range(3)]
                sizes=[v.length for v in columns]
                require(min(sizes)>0 and max(sizes)-min(sizes)<1e-5*max(sizes) and transform.determinant()>0 and all(abs(columns[i].dot(columns[j]))<1e-5*max(sizes)**2 for i in range(3) for j in range(i)), "Unsupported nonuniform/reflected tangent frame")
            pos=self.accessor(attrs["POSITION"],"VEC3", {5126})
            uvkeys=sorted(k for k in attrs if k.startswith("TEXCOORD_"))
            uvs=[self.accessor(attrs[k],"VEC2",{5126,5121,5123}) for k in uvkeys]
            normal=self.accessor(attrs["NORMAL"],"VEC3",{5126}) if "NORMAL" in attrs else None
            tangent=self.accessor(attrs["TANGENT"],"VEC4",{5126}) if "TANGENT" in attrs else None
            color=self.accessor(attrs["COLOR_0"],None,{5126,5121,5123}) if "COLOR_0" in attrs else None
            require(not tangent or normal is not None, "Tangent without normals")
            if tangent:
                self.zero_tangent_vertices += sum(Vector(v[:3]).length == 0 for v in tangent)
            for other in [*uvs,normal,tangent,color]:
                require(other is None or len(other)==len(pos),"Inconsistent attribute count")
            if color:
                require(len(color[0]) in (3,4), "Unsupported color format")
            indices=([int(v[0]) for v in self.accessor(prim["indices"],"SCALAR",{5121,5123,5125})] if "indices" in prim else list(range(len(pos))))
            require(len(indices)%3==0 and all(0<=i<len(pos) for i in indices),"Invalid triangle indices")
            norm_transform=transform.inverted().transposed() if normal else None
            vertices={}
            for i in range(0,len(indices),3):
                corners=[]
                for j in indices[i:i+3]:
                    if j in vertices:
                        corners.append(vertices[j]); continue
                    xyz=coordinate(self.world @ Vector(pos[j]))
                    uv=tuple((key,values[j]) for key,values in zip(uvkeys,uvs))
                    nrm=coordinate((norm_transform @ Vector(normal[j])).normalized()) if normal else None
                    rgba=((*color[j],1.0) if len(color[j])==3 else color[j]) if color else None
                    key=(xyz,uv,nrm,(("COLOR_0",rgba),) if rgba is not None else ())
                    vector=None; address=None
                    if tangent:
                        v=tangent[j]
                        length=Vector(v[:3]).length
                        # Native generators can emit zero tangents on degenerate
                        # UVs. Preserve zero explicitly; never claim it is sound.
                        require(abs(abs(v[3])-1)<1e-5 and (length==0 or abs(length-1)<1e-3),"Invalid tangent basis")
                        vector=(*coordinate((transform @ Vector(v[:3])).normalized()),v[3])
                        address=self.location(attrs["TANGENT"],j)[0]
                    vertices[j]=(key,xyz,vector,address,prim.get("material"))
                    corners.append(vertices[j])
                if normal is None:
                    p,q,r=(Vector(c[1]) for c in corners)
                    flat=tuple((q-p).cross(r-p).normalized())
                    corners=[((c[0][0],c[0][1],flat,c[0][3]),*c[1:]) for c in corners]
                # Preserve actual primitive/index identity for rewriting only
                # generated accessor presence, not the original geometry.
                corners=tuple(corners)
                self.faces.append(corners)
                # Vertex tuples can be shared by coincident faces; key the face
                # itself, and carry the unrotated face object through matching.
                self.face_primitives[id(corners)]=(primitive_id,tuple(indices[i:i+3]))
                self.primitive_faces[primitive_id].append(corners)

    def location(self,index,i):
        a=self.doc["accessors"][index]
        require("sparse" not in a and "bufferView" in a,"Unsupported sparse accessor")
        view=self.doc["bufferViews"][a["bufferView"]]
        require(view.get("buffer",0)==0,"Unexpected buffer")
        formats={5121:"B",5123:"H",5125:"I",5126:"f"}
        require(a["componentType"] in formats and a["type"] in {"SCALAR","VEC2","VEC3","VEC4"},"Unsupported accessor encoding")
        count={"SCALAR":1,"VEC2":2,"VEC3":3,"VEC4":4}[a["type"]]
        fmt="<"+formats[a["componentType"]]*count
        size=struct.calcsize(fmt); stride=view.get("byteStride",size)
        off=view.get("byteOffset",0)+a.get("byteOffset",0)+i*stride
        end=view.get("byteOffset",0)+view["byteLength"]
        require(stride>=size and 0<=off<=end-size and end<=self.bin_length,"Invalid accessor bounds")
        return self.bin+off,fmt

    def accessor(self,index,kind,types):
        a=self.doc["accessors"][index]
        require((kind is None or a["type"]==kind) and a["componentType"] in types,"Unsupported accessor type")
        require(type(a["count"]) is int and 0<a["count"]<=10_000_000,"Invalid accessor count")
        result=[]
        for i in range(a["count"]):
            location,fmt=self.location(index,i)
            row=struct.unpack_from(fmt,self.data,location)
            require(all(math.isfinite(x) for x in row),"Nonfinite geometry attribute")
            if a.get("normalized"):
                require(kind != "SCALAR" and a["componentType"] in (5121,5123),"Unsupported normalized accessor")
                maximum=255 if a["componentType"]==5121 else 65535
                row=tuple(x/maximum for x in row)
            result.append(row)
        return result

    def texture_slots(self, material):
        """Raw channel/UV and sampler properties that import may collapse."""
        result={}
        if material is None:
            return result
        def visit(node,path=()):
            for k,v in node.items():
                if isinstance(v,dict):
                    if k.endswith("Texture") and "index" in v:
                        result[path+(k,)]=v
                    elif k not in ("extras",):
                        visit(v,path+(k,))
        visit(self.doc["materials"][material])
        return result

    def sampler(self, slot):
        texture=self.doc["textures"][slot["index"]]
        require("source" in texture and not texture.get("extensions"), "Unsupported texture source")
        sampler=self.doc["samplers"][texture["sampler"]] if "sampler" in texture else {}
        return {k:sampler.get(k,default) for k,default in (("magFilter",None),("minFilter",None),("wrapS",10497),("wrapT",10497))}

    def texture_signature(self, material):
        if material in self._texture_signatures:
            return self._texture_signatures[material]
        result=[]
        for path,slot in sorted(self.texture_slots(material).items()):
            # Index is a document-local pointer; decoded image content is
            # verified separately by the Blender shader fingerprint.
            semantic={k:v for k,v in slot.items() if k not in ("index","extras")}
            semantic.setdefault("texCoord",0)
            if path[-1]=="normalTexture": semantic.setdefault("scale",1)
            if path[-1]=="occlusionTexture": semantic.setdefault("strength",1)
            result.append((path,semantic,self.sampler(slot)))
        self._texture_signatures[material]=result
        return result

    def restore_textures(self, source, source_material, material):
        before=source.texture_slots(source_material)
        after=self.texture_slots(material)
        require(before.keys()==after.keys(),"Outside material channel bindings changed")
        for path,old in before.items():
            current=after[path]
            # Use candidate's decoded/re-exported image but retain all source
            # textureInfo semantics and the exact source sampler declaration.
            texture=copy.deepcopy(self.doc["textures"][current["index"]])
            src_texture=source.doc["textures"][old["index"]]
            if "sampler" in src_texture:
                sampler=copy.deepcopy(source.doc["samplers"][src_texture["sampler"]])
                samplers=self.doc.setdefault("samplers",[])
                if sampler not in samplers: samplers.append(sampler)
                texture["sampler"]=samplers.index(sampler)
            else:
                texture.pop("sampler",None)
            textures=self.doc["textures"]
            if texture not in textures: textures.append(texture)
            current.clear(); current.update(copy.deepcopy(old)); current["index"]=textures.index(texture)
            for ext in old.get("extensions",{}):
                for key in ("extensionsUsed","extensionsRequired"):
                    if ext in source.doc.get(key,[]) and ext not in self.doc.setdefault(key,[]):
                        self.doc[key].append(ext)
        self._texture_signatures.pop(material,None)

    def append_indices(self, indices):
        offset=self.bin_length+len(self._extra_bin)
        padding=(-offset)%4
        self._extra_bin.extend(b"\0"*padding)
        offset+=padding
        contents=struct.pack(f"<{len(indices)}I",*indices)
        self._extra_bin.extend(contents)
        views=self.doc["bufferViews"]
        view=len(views); views.append({"buffer":0,"byteOffset":offset,"byteLength":len(contents),"target":34963})
        accessors=self.doc["accessors"]
        index=len(accessors); accessors.append({"bufferView":view,"componentType":5125,"count":len(indices),"type":"SCALAR","min":[min(indices)],"max":[max(indices)]})
        return index

    def tangent_presence(self, desired):
        primitives=[]
        for pid,primitive in enumerate(self.mesh["primitives"]):
            existing="TANGENT" in primitive["attributes"]
            groups=defaultdict(list)
            for row in self.primitive_faces[pid]:
                want=desired.get(id(row),existing)
                groups[want].extend(self.face_primitives[id(row)][1])
            require(not (True in groups and not existing), "Export omitted a required outside tangent accessor")
            for want,indices in groups.items():
                new=copy.deepcopy(primitive)
                if not want:
                    new["attributes"].pop("TANGENT",None)
                if len(groups)>1:
                    new["indices"]=self.append_indices(indices)
                primitives.append(new)
        self.mesh["primitives"]=primitives

    def write(self):
        binary=bytes(self.data[self.bin:self.bin+self.bin_length])+bytes(self._extra_bin)
        self.doc["buffers"][0]["byteLength"]=len(binary)
        binary+=b"\0"*((-len(binary))%4)
        content=json.dumps(self.doc,separators=(",",":"),ensure_ascii=False).encode("utf-8")
        content+=b" "*((-len(content))%4)
        tail=struct.pack("<I4s",len(binary),b"BIN\0")+binary
        self.path.write_bytes(struct.pack("<4sIII4s",b"glTF",2,20+len(content)+len(tail),len(content),b"JSON")+content+tail)

    def outside(self,bounds):
        faces=[corners for corners in self.faces if not all(inside(c[1],bounds) for c in corners)]
        require(bool(faces),"Scope must leave raw outside faces")
        return faces


def same_tangent(a,b):
    return (a is None and b is None) or (a is not None and b is not None and abs(a[3]-b[3])<1e-6 and max(abs(x-y) for x,y in zip(a[:3],b[:3]))<=TANGENT_TOLERANCE)


def preserve_or_verify(source,candidate,bounds,transfer=False):
    old,new=source.outside(bounds),candidate.outside(bounds)
    writes={}; materials={}; desired={}; count=0
    def raw_signature(surface,row):
        return tuple((c[0],None if c[2] is None else compact(c[2]),surface.texture_signature(c[4])) for c in row)
    def prefer(a,b):
        return (source.texture_signature(a[0][4])==candidate.texture_signature(b[0][4])
                and all(same_tangent(x[2],y[2]) for x,y in zip(a,b)))
    for a,b,original_candidate in pair_faces(old,new,lambda c:c[0],lambda row:raw_signature(candidate,row),
                          prefer=None if transfer else prefer,
                          source_signature=(lambda row:raw_signature(source,row)) if transfer else None):
        old_mat,new_mat=a[0][4],b[0][4]
        sig=source.texture_signature(old_mat)
        if transfer:
            if new_mat in materials:
                require(sig==source.texture_signature(materials[new_mat]),"Export merged incompatible outside materials")
            else:
                materials[new_mat]=old_mat
            desired[id(original_candidate)]=a[0][2] is not None
        else:
            require(sig==candidate.texture_signature(new_mat),"Raw outside texture sampler/binding changed")
        for left,right in zip(a,b):
            t,u=left[2],right[2]
            if not transfer:
                require((t is None)==(u is None),"Outside tangent presence changed")
            if t is None:
                continue
            count+=1
            if transfer:
                require(u is not None,"Export omitted a required outside tangent accessor")
                local=(candidate.world.to_3x3().inverted() @ Vector(native(t[:3]))).normalized()
                value=(*local,t[3]); addr=right[3]
                require(addr not in writes or same_tangent(writes[addr],value),"Export merged incompatible outside tangent corners")
                writes[addr]=value
            else:
                require(same_tangent(t,u),"Outside tangent basis changed")
    if transfer:
        for addr,value in writes.items():
            struct.pack_into("<4f",candidate.data,addr,*value)
        candidate.tangent_presence(desired)
        for new_mat,old_mat in materials.items():
            if source.texture_signature(old_mat)!=candidate.texture_signature(new_mat):
                candidate.restore_textures(source,old_mat,new_mat)
        candidate.write()
    return count
