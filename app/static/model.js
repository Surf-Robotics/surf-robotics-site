// Orthographic, depth-buffered renderer for the team's binary STL.
(async () => {
  const canvas = document.querySelector('.model-stage canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const help = document.querySelector('#model-help');
  let data;
  try {
    const response = await fetch('/static/feeder.stl');
    if (!response.ok) throw new Error();
    data = new DataView(await response.arrayBuffer());
    if (data.byteLength !== 84 + 50 * data.getUint32(80,true)) throw new Error();
  } catch {
    help.textContent = 'Model unavailable. Try the STL download.';
    return;
  }
  const points = [];
  const min = [Infinity,Infinity,Infinity], max = [-Infinity,-Infinity,-Infinity];
  for (let offset=84; offset<data.byteLength; offset+=50) {
    for (let j=0;j<3;j++) {
      const point = [0,1,2].map(axis => data.getFloat32(offset+12+12*j+4*axis,true));
      point.forEach((v,i) => { min[i]=Math.min(min[i],v); max[i]=Math.max(max[i],v); });
      points.push(point);
    }
  }
  const center = max.map((v,i)=>(v+min[i])/2);
  const vertices = points.map(p=>p.map((v,i)=>v-center[i]));
  const radius = Math.max(...vertices.map(p=>Math.hypot(...p)));
  let yaw=2.5, pitch=0.64, zoom=1, frame;
  const width=canvas.width=780, height=canvas.height=600;
  const image=ctx.createImageData(width,height);
  const depth=new Float32Array(width*height);
  function draw() {
    frame=null;
    image.data.fill(0);
    depth.fill(-Infinity);
    const scale=zoom*height*0.46/radius;
    const c=Math.cos(yaw),s=Math.sin(yaw),u=Math.cos(pitch),v=Math.sin(pitch);
    const projected=vertices.map(([x,y,z])=>{
      const t=x*s+y*c;
      return [width/2+scale*(x*c-y*s),height/2-scale*(t*u+z*v),scale*(z*u-t*v)];
    });
    for(let i=0;i<projected.length;i+=3) {
      const [ax,ay,az]=projected[i], [bx,by,bz]=projected[i+1], [cx,cy,cz]=projected[i+2];
      const dx=bx-ax, dy=by-ay, dz=bz-az, ex=cx-ax, ey=cy-ay, ez=cz-az;
      const nx=dy*ez-dz*ey, ny=dz*ex-dx*ez, nz=dx*ey-dy*ex;
      if (Math.abs(nz)<0.001) continue;
      const light=Math.abs(-0.32*nx-0.6*ny+0.73*nz)/Math.hypot(nx,ny,nz);
      const x0=Math.max(0,Math.ceil(Math.min(ax,bx,cx))), x1=Math.min(width-1,Math.max(ax,bx,cx));
      const y0=Math.max(0,Math.ceil(Math.min(ay,by,cy))), y1=Math.min(height-1,Math.max(ay,by,cy));
      for(let y=y0;y<=y1;y++) for(let x=x0;x<=x1;x++) {
        const b=((x-ax)*ey-(y-ay)*ex)/nz, a=(dx*(y-ay)-dy*(x-ax))/nz;
        if (a<0 || b<0 || a+b>1) continue;
        const z=az+b*dz+a*ez, pixel=y*width+x;
        if (z<=depth[pixel]) continue;
        depth[pixel]=z;
        image.data[pixel*4]=26+130*light;
        image.data[pixel*4+1]=92+154*light;
        image.data[pixel*4+2]=101+130*light;
        image.data[pixel*4+3]=255;
      }
    }
    ctx.putImageData(image,0,0);
  }
  function update() {
    zoom=Math.min(3.5,Math.max(.5,zoom));
    if (!frame) frame=requestAnimationFrame(draw);
  }
  let drag;
  canvas.onpointerdown=e=>{
    canvas.setPointerCapture(e.pointerId);
    drag={x:e.clientX,y:e.clientY,yaw,pitch};
  };
  canvas.onlostpointercapture=()=>{drag=null;};
  canvas.onpointermove=e=>{
    if(!drag) return;
    yaw=drag.yaw+(e.clientX-drag.x)*.012;
    pitch=drag.pitch+(e.clientY-drag.y)*.012;
    update();
  };
  const actions={
    left:()=>yaw-=.3, right:()=>yaw+=.3, up:()=>pitch-=.3, down:()=>pitch+=.3,
    in:()=>zoom*=1.2, out:()=>zoom/=1.2, reset:()=>{yaw=2.5;pitch=.64;zoom=1;}
  };
  document.querySelectorAll('[data-tool]').forEach(b=>b.onclick=()=>{actions[b.dataset.tool]();update();});
  canvas.onkeydown=e=>{
    const key={ArrowLeft:'left',ArrowRight:'right',ArrowUp:'up',ArrowDown:'down','+':'in','=':'in','-':'out',Home:'reset'}[e.key];
    if(key){e.preventDefault();actions[key]();update();}
  };
  draw();
})();
