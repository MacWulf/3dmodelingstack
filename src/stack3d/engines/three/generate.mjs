// Coordinates in units of one part width. +Z points away from the torso.
import * as T from './core.mjs';
import {readFileSync, writeFileSync} from 'node:fs';

const recipes = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const v = xyz => new T.Vector3(...xyz);
const TAU = 2*Math.PI;
function generate(r) {
  const pieces = [];
  const high = r.resolution === 'high';
  function add(g, lens=false) {
    const xyz = Array.from(g.attributes.position.array);
    if (!xyz.every(Number.isFinite)) throw Error('Invalid procedural geometry');
    pieces.push({xyz, uv:Array.from(g.attributes.uv.array), indices: g.index ? Array.from(g.index.array) : null, lens});
  }
  function tube(points,radius,closed=false) {
    const curve = new T.CatmullRomCurve3(points.map(v),closed);
    return new T.TubeGeometry(curve,Math.max(high?16:6,points.length*(high?3:1)),radius,high?8:6,closed);
  }
  const disk = (radius,z,depth) => new T.CylinderGeometry(radius,radius,depth,high?32:16)
      .rotateX(Math.PI/2).translate(0,0,z);
  const t = r.thickness;
  if (r.generator==='glasses') {
    for (const sign of [-1,1]) {
      const center = sign*.27, a=.212, b=r.height/2;
      const samples = high?32:24;
      const points = Array.from({length:samples},(_,i)=>{
        const power = x => Math.sign(x)*Math.abs(x)**.78;
        return [center+a*power(Math.cos(i*TAU/samples)),b*power(Math.sin(i*TAU/samples)),t];
      });
      add(tube(points,t,true));
      const lens = new T.Shape(points.map(([x,y])=>new T.Vector2(x,y)));
      add(new T.ShapeGeometry(lens).translate(0,0,t*.82),true);
      add(tube([[sign*.482,0,t],[sign*.499,0,-.055],[sign*.515,0,-r.temple*.76],
        [sign*.495,-.08,-r.temple]],t*.78));
    }
    add(tube([[-.058,.01,t],[0,.045,t],[.058,.01,t]],t*.84));
  } else if (r.generator==='button') {
    const shape = new T.Shape();
    shape.absarc(0,0,.46,0,TAU,false);
    for(const x of [-.14,.14]) for(const y of [-.14,.14]) {
      const hole = new T.Path();
      hole.absarc(x,y,.06,0,TAU,true);
      shape.holes.push(hole);
    }
    add(new T.ExtrudeGeometry(shape,{depth:.12,bevelSize:.02,bevelThickness:.02,
        bevelSegments:high?2:1,curveSegments:high?12:5}).translate(0,0,.02));
    add(new T.TorusGeometry(.44,.04,high?8:5,high?40:18).translate(0,0,.15));
  } else if (r.generator==='ring') {
    add(new T.TorusGeometry(.45,.05,high?12:6,high?48:24).translate(0,0,.05));
  } else if (r.generator==='buckle') {
    const h=r.height/2;
    add(tube([[-.46,-h,t],[0,-h,t],[.46,-h,t],[.46,0,t],[.46,h,t],[0,h,t],[-.46,h,t],[-.46,0,t]],t,true));
    add(tube([[0,-h,t],[0,h,t]],t));
  } else if (r.generator==='ornament') {
    for (let i=0;i<r.petals;i++)
      add(new T.SphereGeometry(1,high?16:8,high?10:5).scale(.12,.23,.055).translate(0,.27,.055).rotateZ(TAU*i/r.petals));
    add(disk(.145,.08,.16));
  } else if (r.generator==='custom') {
    for (const p of r.primitives) {
      const g = {
        box:()=>new T.BoxGeometry(), sphere:()=>new T.SphereGeometry(.5,high?16:8,high?10:5),
        cylinder:()=>disk(.5,0,1),torus:()=>new T.TorusGeometry(.45,.05,8,32),
        tube:()=>tube(p.points,t),
        lathe:()=>new T.LatheGeometry(p.profile.map(([x,y])=>new T.Vector2(x,y)),high?32:16),
        extrude:()=>new T.ExtrudeGeometry(new T.Shape(p.profile.map(([x,y])=>new T.Vector2(x,y))),
          {depth:1,bevelEnabled:false})
      }[p.shape]();
      g.scale(...p.size).applyMatrix4(new T.Matrix4().makeRotationFromEuler(new T.Euler(...p.rotation))).translate(...p.center);
      if (p.mirror) {
        const mirrored = g.index ? g.toNonIndexed() : g.clone();
        mirrored.scale(-1,1,1);
        const a = mirrored.attributes.position.array;
        for(let i=0;i<a.length;i+=9) for(let j=0;j<3;j++)
          [a[i+j],a[i+3+j]]=[a[i+3+j],a[i+j]];
        const uv = mirrored.attributes.uv.array;
        for(let i=0;i<uv.length;i+=6) for(let j=0;j<2;j++)
          [uv[i+j],uv[i+2+j]]=[uv[i+2+j],uv[i+j]];
        add(mirrored);
      }
      add(g);
    }
  } else throw Error('Unknown generator');
  return pieces;
}
writeFileSync(process.argv[3],JSON.stringify(recipes.map(generate)));
