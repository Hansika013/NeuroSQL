/* Landing-page hero scene: database stacks linked by glowing query paths,
 * with floating result "cards" and a light dust field. Everything sits around
 * the edges of the frame so the headline in the middle stays readable.
 *
 *   const hero = mountHero3D(el);   // returns null when WebGL is unavailable
 */
import * as THREE from 'three';

const REDUCED = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const isDark = () => document.documentElement.getAttribute('data-theme') === 'dark';
const cssVar = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

function colors() {
  const dark = isDark();
  return {
    disk: new THREE.Color(dark ? '#1a2644' : '#f8fafc'),
    rim: new THREE.Color(dark ? '#60a5fa' : '#2563eb'),
    path: new THREE.Color(dark ? '#3b82f6' : '#2563eb'),
    packet: new THREE.Color(dark ? '#5eead4' : '#0d9488'),
    dust: new THREE.Color(dark ? '#93c5fd' : '#64748b'),
    card: dark ? { bg: '#111a2e', line: '#2d3b58', head: '#3b82f6', text: '#a8b4c8' }
               : { bg: '#ffffff', line: '#e2e8f0', head: '#2563eb', text: '#94a3b8' },
    dark,
  };
}

/* A little "result table" drawn on a canvas and used as a texture. */
function cardTexture(c, seed) {
  const cv = document.createElement('canvas');
  cv.width = 320; cv.height = 200;
  const g = cv.getContext('2d');
  const r = 22;
  g.fillStyle = c.bg;
  g.strokeStyle = c.line; g.lineWidth = 4;
  g.beginPath(); g.roundRect(4, 4, 312, 192, r); g.fill(); g.stroke();
  g.fillStyle = c.head; g.beginPath(); g.roundRect(24, 24, 90, 14, 7); g.fill();
  g.fillStyle = c.line; g.fillRect(24, 56, 272, 3);
  for (let i = 0; i < 4; i++) {
    const y = 78 + i * 28;
    g.fillStyle = c.text; g.globalAlpha = 0.55;
    g.beginPath(); g.roundRect(24, y, 70 + ((seed * 37 + i * 53) % 60), 10, 5); g.fill();
    g.beginPath(); g.roundRect(236 - ((seed * 13 + i * 29) % 40), y, 60 + ((seed * 13 + i * 29) % 40), 10, 5); g.fill();
    g.globalAlpha = 1;
  }
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

export function mountHero3D(container) {
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
  } catch (e) { return null; }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.75));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.domElement.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;display:block;';
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 200);
  camera.position.set(0, 0, 30);

  const root = new THREE.Group();
  scene.add(root);

  scene.add(new THREE.HemisphereLight(0xffffff, 0x8aa0c0, 1.4));
  const key = new THREE.DirectionalLight(0xffffff, 2.2); key.position.set(-6, 10, 12); scene.add(key);
  const glow = new THREE.PointLight(0x3b82f6, 30, 40); glow.position.set(0, 0, 4); scene.add(glow);

  let c = colors();

  /* ── Database stacks ── */
  const diskGeo = new THREE.CylinderGeometry(1.5, 1.5, 0.62, 64, 1);
  const rimGeo = new THREE.TorusGeometry(1.5, 0.035, 8, 96);
  const diskMat = new THREE.MeshPhysicalMaterial({ color: c.disk, roughness: 0.28, metalness: 0.15, clearcoat: 1, clearcoatRoughness: 0.2 });
  const rimMat = new THREE.MeshBasicMaterial({ color: c.rim });
  const ledMat = new THREE.MeshBasicMaterial({ color: c.packet });

  const STACKS = [
    { p: [-12.5, 3.6, -2], s: 1.0 }, { p: [-10.2, -4.6, 1.5], s: 0.85 },
    { p: [12.3, 4.2, -1], s: 0.95 }, { p: [10.4, -4.2, 2.5], s: 0.8 },
    { p: [-18, 9.5, -10], s: 0.6 }, { p: [18, -9.5, -9], s: 0.6 },
  ];
  const stacks = STACKS.map(({ p, s }, i) => {
    const g = new THREE.Group();
    for (let k = 0; k < 3; k++) {
      const y = (k - 1) * 0.82;
      const disk = new THREE.Mesh(diskGeo, diskMat); disk.position.y = y; g.add(disk);
      const rimTop = new THREE.Mesh(rimGeo, rimMat); rimTop.rotation.x = Math.PI / 2; rimTop.position.y = y + 0.31; g.add(rimTop);
      const rimBot = rimTop.clone(); rimBot.position.y = y - 0.31; g.add(rimBot);
      const led = new THREE.Mesh(new THREE.SphereGeometry(0.07, 12, 12), ledMat);
      led.position.set(0.95, y, 1.18); g.add(led);
    }
    g.position.set(...p);
    g.scale.setScalar(s);
    g.rotation.set(0.35, -p[0] * 0.03, 0.08 * (i % 2 ? 1 : -1));
    g.userData = { base: new THREE.Vector3(...p), phase: i * 1.3 };
    root.add(g);
    return g;
  });

  /* ── Query paths between stacks, arcing behind the headline ── */
  const PAIRS = [[0, 2], [1, 3], [0, 3], [1, 2], [4, 2], [5, 0]];
  const pathMat = new THREE.MeshBasicMaterial({ color: c.path, transparent: true, opacity: 0.28 });
  const packetMat = new THREE.MeshBasicMaterial({ color: c.packet });
  const packetGeo = new THREE.SphereGeometry(0.13, 16, 16);
  const paths = PAIRS.map(([a, b], i) => {
    const A = stacks[a].position.clone(), B = stacks[b].position.clone();
    const mid = A.clone().lerp(B, 0.5); mid.z -= 9; mid.y += (i % 2 ? -3 : 3);
    const curve = new THREE.QuadraticBezierCurve3(A, mid, B);
    root.add(new THREE.Mesh(new THREE.TubeGeometry(curve, 80, 0.028, 6, false), pathMat));
    const packets = [0, 0.33, 0.66].map(off => {
      const m = new THREE.Mesh(packetGeo, packetMat);
      root.add(m);
      return { m, t: (off + i * 0.11) % 1 };
    });
    return { curve, packets, speed: 0.06 + (i % 3) * 0.02, dir: i % 2 ? -1 : 1 };
  });

  /* ── Floating result cards ── */
  const cards = [];
  const CARD_POS = [[-15, -1, -5], [15.5, -0.5, -6], [-20, 12, -14], [20, 12, -13], [-14, 8, -14], [14, -9, -12]];
  CARD_POS.forEach((p, i) => {
    const mat = new THREE.MeshBasicMaterial({ map: cardTexture(c.card, i + 1), transparent: true, opacity: 0.92, side: THREE.DoubleSide });
    const m = new THREE.Mesh(new THREE.PlaneGeometry(3.2, 2), mat);
    m.position.set(...p);
    m.rotation.set(0.1, -p[0] * 0.035, (i % 2 ? 0.08 : -0.06));
    m.userData = { base: new THREE.Vector3(...p), phase: i * 0.9 };
    root.add(m);
    cards.push(m);
  });

  /* ── Dust ── */
  const N = 520, dustPos = new Float32Array(N * 3);
  for (let i = 0; i < N; i++) {
    dustPos[i * 3] = (Math.random() - 0.5) * 60;
    dustPos[i * 3 + 1] = (Math.random() - 0.5) * 34;
    dustPos[i * 3 + 2] = -Math.random() * 30 + 4;
  }
  const dustGeo = new THREE.BufferGeometry();
  dustGeo.setAttribute('position', new THREE.BufferAttribute(dustPos, 3));
  const dustMat = new THREE.PointsMaterial({ color: c.dust, size: 0.07, transparent: true, opacity: c.dark ? 0.6 : 0.45, depthWrite: false });
  const dust = new THREE.Points(dustGeo, dustMat);
  scene.add(dust);

  function recolor() {
    c = colors();
    diskMat.color = c.disk; rimMat.color = c.rim; ledMat.color = c.packet;
    pathMat.color = c.path; packetMat.color = c.packet;
    dustMat.color = c.dust; dustMat.opacity = c.dark ? 0.6 : 0.45;
    cards.forEach((m, i) => { m.material.map.dispose(); m.material.map = cardTexture(c.card, i + 1); m.material.needsUpdate = true; });
    glow.intensity = c.dark ? 40 : 18;
  }
  recolor();
  window.addEventListener('themechange', recolor);

  /* ── Sizing: keep the stacks framed at the edges for any aspect ratio ── */
  function resize() {
    const w = container.clientWidth, h = container.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    // Wider screens show more; narrow ones pull the camera back a little.
    camera.position.z = w / h < 1.2 ? 44 : w / h < 1.6 ? 34 : 30;
    camera.updateProjectionMatrix();
  }
  const ro = new ResizeObserver(resize); ro.observe(container); resize();

  /* ── Interaction: pointer parallax + scroll drift ── */
  const target = { x: 0, y: 0 };
  const onMove = e => { target.x = e.clientX / innerWidth - 0.5; target.y = e.clientY / innerHeight - 0.5; };
  window.addEventListener('pointermove', onMove, { passive: true });

  const clock = new THREE.Clock();
  let raf = 0, visible = true;
  const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible) loop(); });
  io.observe(container);

  function frame(t, dt) {
    root.rotation.y += ((target.x * 0.22) - root.rotation.y) * 0.04;
    root.rotation.x += ((target.y * 0.12) - root.rotation.x) * 0.04;
    root.position.y = Math.min(window.scrollY, 1200) * 0.006;

    stacks.forEach(s => {
      const { base, phase } = s.userData;
      s.position.y = base.y + Math.sin(t * 0.8 + phase) * 0.35;
      s.rotation.y += dt * 0.18;
    });
    cards.forEach(m => {
      const { base, phase } = m.userData;
      m.position.y = base.y + Math.sin(t * 0.6 + phase) * 0.5;
      m.rotation.z = Math.sin(t * 0.4 + phase) * 0.06;
    });
    paths.forEach(p => p.packets.forEach(k => {
      k.t = (k.t + dt * p.speed * p.dir + 1) % 1;
      k.m.position.copy(p.curve.getPoint(k.t));
      const s = 0.7 + Math.sin(k.t * Math.PI) * 0.6;
      k.m.scale.setScalar(s);
    }));
    dust.rotation.y = t * 0.01;
    renderer.render(scene, camera);
  }

  function loop() {
    cancelAnimationFrame(raf);
    if (!visible || document.hidden || REDUCED) return;
    raf = requestAnimationFrame(loop);
    frame(clock.elapsedTime, Math.min(clock.getDelta(), 0.05));
  }
  document.addEventListener('visibilitychange', () => { clock.getDelta(); loop(); });

  if (REDUCED) frame(1.5, 0); else loop();
  window.addEventListener('themechange', () => { if (REDUCED) frame(1.5, 0); });

  return {
    dispose() {
      cancelAnimationFrame(raf); ro.disconnect(); io.disconnect();
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('themechange', recolor);
      renderer.dispose(); container.innerHTML = '';
    }
  };
}
