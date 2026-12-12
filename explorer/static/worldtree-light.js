// Recombine the lit WebGL sculpture with a low-resolution optical bloom. The
// labels and catalog seal remain separate DOM layers over this transparent frame.
import * as T from './vendor/three/three.module.min.js';

const vertexShader=`
  varying vec2 screenUV;
  void main(){ screenUV=uv; gl_Position=vec4(position.xy,0.,1.); }
`;
function pass(fragmentShader,uniforms,toneMapped=false){
  return new T.ShaderMaterial({vertexShader,fragmentShader:'varying vec2 screenUV;\n'+fragmentShader,
    uniforms,toneMapped,depthTest:false,depthWrite:false,blending:T.NoBlending});
}
function target(depthBuffer=false) {
  return new T.WebGLRenderTarget(1,1,{type:T.HalfFloatType,depthBuffer,stencilBuffer:false,
    minFilter:T.LinearFilter,magFilter:T.LinearFilter,generateMipmaps:false});
}

export function createCrownBloom(renderer){
  if(!renderer.extensions.has('EXT_color_buffer_float'))return null;
  const gl=renderer.getContext();
  const supported=gl.getInternalformatParameter(gl.RENDERBUFFER,gl.RGBA16F,gl.SAMPLES);
  const samples=Math.max(0,...supported.filter(n=>n<=4));
  if(samples<2)return null;
  const frame=target(true),soft=target(),scratch=target();
  frame.samples=samples;
  const camera=new T.Camera(),scene=new T.Scene(),texel=new T.Vector2(),step=new T.Vector2();
  const bright=pass(`
    uniform sampler2D source; uniform vec2 texel;
    vec3 glow(vec2 uv) {
      vec3 c=texture2D(source,uv).rgb;
      float peak=max(max(c.r,c.g),c.b);
      return c*smoothstep(.16,1.24,peak);
    }
    void main(){
      vec3 c=glow(screenUV+texel)+glow(screenUV-texel)
            +glow(screenUV+vec2(texel.x,-texel.y))+glow(screenUV+vec2(-texel.x,texel.y));
      gl_FragColor=vec4(c*.25,1.);
    }`,{source:{value:frame.texture},texel:{value:texel}});
  const blur=pass(`
    uniform sampler2D source; uniform vec2 stepSize;
    void main(){
      vec3 c=texture2D(source,screenUV).rgb*.227027;
      c+=(texture2D(source,screenUV+stepSize*1.384615).rgb+texture2D(source,screenUV-stepSize*1.384615).rgb)*.316216;
      c+=(texture2D(source,screenUV+stepSize*3.230769).rgb+texture2D(source,screenUV-stepSize*3.230769).rgb)*.070270;
      gl_FragColor=vec4(c,1.);
    }`,{source:{value:null},stepSize:{value:step}});
  const finish=pass(`
    uniform sampler2D base; uniform sampler2D haze;
    void main(){
      vec4 surface=texture2D(base,screenUV);
      vec3 scattered=texture2D(haze,screenUV).rgb*.87;
      float coverage=clamp(max(max(scattered.r,scattered.g),scattered.b)*1.85,0.,1.);
      float alpha=surface.a+(1.-surface.a)*coverage;
      gl_FragColor=vec4((surface.rgb+scattered)/max(alpha,.0001),alpha);
      #include <tonemapping_fragment>
      #include <colorspace_fragment>
      gl_FragColor.rgb*=alpha;
    }`,{base:{value:frame.texture},haze:{value:soft.texture}},true);
  const geometry=new T.BufferGeometry();
  geometry.setAttribute('position',new T.Float32BufferAttribute([-1,-1,0, 3,-1,0, -1,3,0],3));
  geometry.setAttribute('uv',new T.Float32BufferAttribute([0,0,2,0,0,2],2));
  const triangle=new T.Mesh(geometry,bright);triangle.frustumCulled=false;scene.add(triangle);
  const size=new T.Vector2();
  function drawPass(material,destination){
    triangle.material=material;renderer.setRenderTarget(destination);renderer.render(scene,camera);
  }
  return {
    render(sculpture,lens){
      renderer.getDrawingBufferSize(size);
      if(frame.width!==size.x || frame.height!==size.y){
        frame.setSize(size.x,size.y);
        const w=Math.max(1,Math.ceil(size.x/4)),h=Math.max(1,Math.ceil(size.y/4));
        soft.setSize(w,h);scratch.setSize(w,h);texel.set(1/size.x,1/size.y);
      }
      renderer.setRenderTarget(frame);renderer.render(sculpture,lens);
      drawPass(bright,soft);
      const radius=1.55*renderer.getPixelRatio();
      blur.uniforms.source.value=soft.texture;step.set(radius/soft.width,0);drawPass(blur,scratch);
      blur.uniforms.source.value=scratch.texture;step.set(0,radius/soft.height);drawPass(blur,soft);
      drawPass(finish,null);
    },
    dispose(){
      for(const r of [frame,soft,scratch,bright,blur,finish,geometry])r.dispose();
    }
  };
}
