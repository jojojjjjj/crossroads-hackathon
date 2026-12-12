import * as THREE from "./vendor/three/three.module.min.js";
import { GLTFLoader } from "./vendor/three/addons/loaders/GLTFLoader.js";

let loading;

export function loadBlenderTree() {
  loading ??= createView().catch(error => {
    loading = undefined;
    throw error;
  });
  return loading;
}

async function createView() {
  const {scene: model} = await new GLTFLoader().loadAsync("/models/worldtree-preview.glb");
  const bounds = new THREE.Box3().setFromObject(model).getBoundingSphere(new THREE.Sphere());
  if (!(bounds.radius > 0)) throw new Error("The Blender preview model has no visible geometry");

  const scene = new THREE.Scene();
  const pivot = new THREE.Group();
  model.position.sub(bounds.center);
  pivot.add(model);
  scene.add(pivot, new THREE.HemisphereLight(0xffefd3, 0x31453e, 2.6));
  const key = new THREE.DirectionalLight(0xffedc3, 2.7);
  key.position.set(-3, 6, 5);
  scene.add(key);

  const extent = bounds.radius * 1.06;
  const camera = new THREE.OrthographicCamera(-extent, extent, extent, -extent, extent * .1, extent * 8);
  camera.position.set(0, extent * .38, extent * 4);
  camera.lookAt(0, 0, 0);

  const renderer = new THREE.WebGLRenderer({alpha: true, antialias: true});
  renderer.setSize(384, 384, false);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  let rotation = 0;
  const draw = angle => {
    rotation = angle;
    if (renderer.getContext().isContextLost()) return;
    pivot.rotation.y = rotation + .35;
    renderer.render(scene, camera);
  };
  const canvas = renderer.domElement;
  canvas.addEventListener("webglcontextlost", () => { canvas.hidden = true; });
  canvas.addEventListener("webglcontextrestored", () => {
    canvas.hidden = false;
    draw(rotation);
  });
  return {canvas, draw};
}
