// 3d-звезда на первом экране: пухлая глянцевая звезда в цветах бренда.
// покачивается, следит за мышкой, крутится по инерции, если дернуть. не рисует, когда не видна.
import * as THREE from '/s/vendor/three.module.min.js';
import { RoomEnvironment } from '/s/vendor/RoomEnvironment.js';

export function mountStar(el, opt = {}) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });   // бросит исключение без webgl — тогда остается svg-звезда
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  el.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
  camera.position.set(0, 0, 7.2);

  const shape = new THREE.Shape();
  const N = 5, R = 1.55, r = 0.78, round = 0.22, pts = [];
  for (let i = 0; i < N * 2; i++) {
    const a = Math.PI / 2 + i * Math.PI / N, rad = i % 2 ? r : R;
    pts.push(new THREE.Vector2(Math.cos(a) * rad, Math.sin(a) * rad));
  }
  pts.forEach((p, i) => {
    const prev = pts[(i - 1 + pts.length) % pts.length], next = pts[(i + 1) % pts.length];
    const t = i % 2 ? round * 0.6 : round;
    const a = p.clone().lerp(prev, t), b = p.clone().lerp(next, t);
    if (i === 0) shape.moveTo(a.x, a.y); else shape.lineTo(a.x, a.y);
    shape.quadraticCurveTo(p.x, p.y, b.x, b.y);
  });
  let geo, mat;
  if (opt.shape === 'gem') {   // ограненный кристалл (grace plus): профиль «бриллианта», вращенный по 8 граням
    // огранка «бриллиант»: шип снизу, пояс, корона, площадка; 16 граней по кругу, плоские грани ловят блики
    const prof = [new THREE.Vector2(0, -1.5), new THREE.Vector2(1.38, 0.05), new THREE.Vector2(1.38, 0.18), new THREE.Vector2(1.12, 0.52), new THREE.Vector2(0.74, 0.78), new THREE.Vector2(0, 0.78)];
    geo = new THREE.LatheGeometry(prof, 16);
    geo = geo.toNonIndexed(); geo.computeVertexNormals();
    mat = new THREE.MeshPhysicalMaterial({ color: 0xffa23a, roughness: 0.06, metalness: 0.35, clearcoat: 1, clearcoatRoughness: 0.02, flatShading: true,
      iridescence: 0.5, iridescenceIOR: 1.6, sheen: 0.6, sheenColor: new THREE.Color(0xffe6b0), emissive: 0x6a2a00, emissiveIntensity: 0.45 });
  } else {
    geo = new THREE.ExtrudeGeometry(shape, { depth: 0.32, bevelEnabled: true, bevelThickness: 0.34, bevelSize: 0.26, bevelSegments: 12, curveSegments: 24 });
    geo.center();
    mat = new THREE.MeshPhysicalMaterial({ color: 0xff8a1f, roughness: 0.22, metalness: 0, clearcoat: 1, clearcoatRoughness: 0.08,
      sheen: 0.4, sheenColor: new THREE.Color(0xffd27a), emissive: 0x521f00, emissiveIntensity: 0.35 });
  }
  const star = new THREE.Mesh(geo, mat);
  scene.add(star);
  const key = new THREE.DirectionalLight(0xfff1d6, 2.2); key.position.set(-3, 4, 5); scene.add(key);
  const rim = new THREE.DirectionalLight(0xffb347, 3.0); rim.position.set(4, -2, -3); scene.add(rim);
  scene.add(new THREE.AmbientLight(0xff9b40, 0.35));

  let lastW = 0, lastH = 0;
  function size() {
    const w = el.clientWidth, h = el.clientHeight;
    if (!w || !h || (w === lastW && h === lastH)) return;
    lastW = w; lastH = h;
    renderer.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  size();
  window.addEventListener('resize', size);
  // блок мог быть скрыт (открыт другой раздел сайта) — размер 0 или старый; пересчитываем, как только блок меняет размер или появляется
  try { new ResizeObserver(() => { size(); go(); }).observe(el); } catch (_) {}

  let mx = 0, my = 0, tx = 0, ty = 0, drag = null, spin = 0, vel = 0, hop = 0, visible = true, raf = 0;
  window.addEventListener('pointermove', e => {
    const b = el.getBoundingClientRect();
    mx = Math.max(-1.5, Math.min(1.5, ((e.clientX - b.left) / b.width - 0.5) * 2));
    my = Math.max(-1.5, Math.min(1.5, ((e.clientY - b.top) / b.height - 0.5) * 2));
    if (drag != null) { vel = (e.clientX - drag) * 0.012; spin += vel; drag = e.clientX; }
  }, { passive: true });
  el.addEventListener('pointerdown', e => { drag = e.clientX; try { el.setPointerCapture(e.pointerId); } catch (_) {} });
  window.addEventListener('pointerup', () => { drag = null; });

  const clock = new THREE.Clock();
  function tick() {
    raf = 0;
    if (!visible || document.hidden || !el.clientWidth) return;
    if (!el.isConnected) { renderer.dispose(); return; }
    const t = clock.getElapsedTime();
    if (drag == null) { vel *= 0.95; spin += vel; }
    hop *= 0.9;
    tx += (mx * 0.35 - tx) * 0.06; ty += (my * 0.25 - ty) * 0.06;
    star.rotation.y = (opt.shape === 'gem' ? t * 0.5 : Math.sin(t * 0.6) * 0.45) + tx + spin;   // кристалл вращается непрерывно — видно грани
    star.rotation.x = ty + Math.sin(t * 0.8) * 0.06 + (opt.shape === 'gem' ? 0.18 : 0);
    star.rotation.z = Math.sin(t * 0.5) * 0.08;
    star.position.y = Math.sin(t * 1.1) * 0.12 + hop * 0.5;
    const s = 1 + hop * 0.12;
    star.scale.set(s, s, s);
    renderer.render(scene, camera);
    raf = requestAnimationFrame(tick);
  }
  const go = () => { if (!raf) raf = requestAnimationFrame(tick); };
  new IntersectionObserver(es => { visible = es[0].isIntersecting; if (visible) go(); }).observe(el);
  document.addEventListener('visibilitychange', go);
  go();
  // выбор пакета: звезда подпрыгивает и делает оборот
  return { bump(power = 1) { vel += 0.09 * power; hop = Math.min(1, hop + 0.6 * power); go(); } };
}
