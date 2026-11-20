/* 3D schema graph for the Schema Explorer.
 *
 * Tables are rounded blocks (height ~ column count), foreign keys are arched
 * links with a pulse travelling from the referencing table to the referenced
 * one. Orbit / zoom with the mouse; click a table to select it.
 *
 *   const graph = mountSchemaGraph(el, schema, { onSelect: name => ... });
 *   graph.select('orders'); graph.update(newSchema); graph.dispose();
 */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';

const cssVar = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const REDUCED = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function palette() {
  const dark = document.documentElement.getAttribute('data-theme') === 'dark';
  return {
    dark,
    node: new THREE.Color(dark ? '#1b2a4a' : '#ffffff'),
    nodeEdge: new THREE.Color(cssVar('--border-strong') || '#cbd5e1'),
    accent: new THREE.Color(cssVar('--accent') || '#2563eb'),
    teal: new THREE.Color('#0d9488'),
    link: new THREE.Color(dark ? '#60a5fa' : '#2563eb'),
    grid: new THREE.Color(cssVar('--border') || '#e2e8f0'),
  };
}

/* Simple 3D force-directed layout: repulsion between all tables, springs on
   foreign keys, gentle pull to the centre. Deterministic start positions so
   the same schema always lands the same way. */
function layout(names, edges) {
  const n = names.length;
  const pos = names.map((_, i) => {
    const phi = Math.acos(1 - 2 * (i + 0.5) / n), theta = Math.PI * (1 + Math.sqrt(5)) * i;
    const r = 6 + n * 0.9;
    return new THREE.Vector3(r * Math.sin(phi) * Math.cos(theta), r * Math.cos(phi) * 0.5, r * Math.sin(phi) * Math.sin(theta));
  });
  if (n < 2) return pos;
  const idx = Object.fromEntries(names.map((t, i) => [t, i]));
  const springLen = 9, force = names.map(() => new THREE.Vector3());
  const tmp = new THREE.Vector3();
  for (let it = 0; it < 420; it++) {
    force.forEach(f => f.set(0, 0, 0));
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
      tmp.subVectors(pos[i], pos[j]);
      const d = Math.max(tmp.length(), 0.5);
      tmp.multiplyScalar(180 / (d * d * d));
      force[i].add(tmp); force[j].sub(tmp);
    }
    edges.forEach(e => {
      const a = idx[e.from], b = idx[e.to];
      if (a === undefined || b === undefined || a === b) return;
      tmp.subVectors(pos[b], pos[a]);
      const d = Math.max(tmp.length(), 0.01);
      tmp.multiplyScalar((d - springLen) * 0.06 / d);
      force[a].add(tmp); force[b].sub(tmp);
    });
    const cool = 1 - it / 420;
    for (let i = 0; i < n; i++) {
      force[i].addScaledVector(pos[i], -0.012);
      force[i].y *= 0.45;                       // keep the graph wide and flat-ish
      force[i].clampLength(0, 2);
      pos[i].addScaledVector(force[i], cool);
    }
  }
  // Centre the result.
  const c = new THREE.Vector3();
  pos.forEach(p => c.add(p)); c.divideScalar(n);
  pos.forEach(p => p.sub(c));
  return pos;
}

export function mountSchemaGraph(container, schema, { onSelect } = {}) {
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: false });
  } catch (e) {
    container.innerHTML = '<div class="g3-fallback">3D view needs WebGL, which is not available in this browser.</div>';
    return { select() {}, update() {}, dispose() {}, ok: false };
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.domElement.className = 'g3-canvas';
  container.appendChild(renderer.domElement);

  const labels = new CSS2DRenderer();
  labels.domElement.className = 'g3-labels';
  container.appendChild(labels.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 800);
  camera.position.set(0, 9, 24);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.autoRotate = !REDUCED;
  controls.autoRotateSpeed = 0.8;
  controls.minDistance = 6;
  controls.maxDistance = 260;
  controls.maxPolarAngle = Math.PI * 0.49;
  controls.addEventListener('start', () => { controls.autoRotate = false; });

  scene.add(new THREE.HemisphereLight(0xffffff, 0xdbe4f0, 2.4));
  const fill = new THREE.DirectionalLight(0xffffff, 1.1);
  fill.position.set(-10, 6, 14);
  scene.add(fill);
  const sun = new THREE.DirectionalLight(0xffffff, 1.8);
  sun.position.set(8, 16, 10);
  scene.add(sun);

  let pal = palette();
  const grid = new THREE.GridHelper(80, 40, pal.grid, pal.grid);
  grid.material.transparent = true; grid.material.opacity = 0.55;
  scene.add(grid);

  const world = new THREE.Group();
  scene.add(world);

  let nodes = {}, links = [], selected = null, hovered = null;
  const focus = new THREE.Vector3(), home = new THREE.Vector3();
  const pickables = [];

  function clear() {
    world.traverse(o => {
      if (o.geometry) o.geometry.dispose();
      if (o.material) (Array.isArray(o.material) ? o.material : [o.material]).forEach(m => m.dispose());
    });
    world.clear();
    Object.values(nodes).forEach(n => n.label.element.remove());
    nodes = {}; links = []; pickables.length = 0;
  }

  function build(data) {
    clear();
    const names = Object.keys(data || {}).sort();
    const edges = [];
    names.forEach(t => (data[t].foreign_keys || []).forEach(fk => {
      if (data[fk.referred_table]) edges.push({ from: t, to: fk.referred_table, cols: fk.columns || [] });
    }));
    const pos = layout(names, edges);

    names.forEach((name, i) => {
      const cols = (data[name].columns || []).length;
      const h = 1.4 + Math.min(cols, 30) * 0.34;
      const group = new THREE.Group();
      group.position.copy(pos[i]).setY(pos[i].y + h / 2);

      const body = new THREE.Mesh(
        new RoundedBoxGeometry(4.2, h, 2.8, 4, 0.28),
        new THREE.MeshStandardMaterial({ color: pal.node, roughness: 0.45, metalness: 0.05, emissive: pal.accent, emissiveIntensity: 0, transparent: true })
      );
      body.userData.table = name;
      group.add(body);
      pickables.push(body);

      const cap = new THREE.Mesh(
        new RoundedBoxGeometry(4.24, 0.24, 2.84, 3, 0.1),
        new THREE.MeshStandardMaterial({ color: pal.accent, roughness: 0.3, emissive: pal.accent, emissiveIntensity: 0.25 })
      );
      cap.position.y = h / 2;
      group.add(cap);

      // Column "rows" etched on the front face.
      const rows = Math.min(cols, 8);
      const rowMat = new THREE.MeshBasicMaterial({ color: pal.nodeEdge, transparent: true, opacity: 0.8 });
      for (let r = 0; r < rows; r++) {
        const bar = new THREE.Mesh(new THREE.PlaneGeometry(r === 0 ? 2.2 : 3.2 - (r % 3) * 0.5, 0.1), rowMat);
        bar.position.set(-0.3 + (r === 0 ? -0.2 : 0), h / 2 - 0.5 - r * ((h - 0.8) / Math.max(rows, 1)), 1.411);
        group.add(bar);
      }

      const el = document.createElement('button');
      el.type = 'button';
      el.className = 'g3-label';
      el.innerHTML = `<span class="n"></span><span class="c"></span>`;
      el.querySelector('.n').textContent = name;
      el.querySelector('.c').textContent = `${cols} col${cols === 1 ? '' : 's'}`;
      el.addEventListener('click', () => { select(name); onSelect && onSelect(name); });
      const label = new CSS2DObject(el);
      label.position.set(0, h / 2 + 1.9, 0);
      group.add(label);

      world.add(group);
      nodes[name] = { group, body, cap, label, h };
    });

    edges.forEach(e => {
      const a = nodes[e.from], b = nodes[e.to];
      const start = a.group.position.clone(), end = b.group.position.clone();
      start.y += a.h / 2; end.y += b.h / 2;
      const mid = start.clone().lerp(end, 0.5);
      mid.y += 3 + start.distanceTo(end) * 0.2;
      const curve = new THREE.QuadraticBezierCurve3(start, mid, end);
      const tube = new THREE.Mesh(
        new THREE.TubeGeometry(curve, 64, 0.08, 8, false),
        new THREE.MeshBasicMaterial({ color: pal.link, transparent: true, opacity: 0.7 })
      );
      world.add(tube);
      const pulse = new THREE.Mesh(
        new THREE.SphereGeometry(0.26, 16, 16),
        new THREE.MeshBasicMaterial({ color: pal.teal })
      );
      world.add(pulse);
      const head = new THREE.Mesh(new THREE.ConeGeometry(0.3, 0.7, 16), new THREE.MeshBasicMaterial({ color: pal.link, transparent: true, opacity: 0.8 }));
      head.position.copy(curve.getPoint(0.97));
      head.lookAt(curve.getPoint(1));
      head.rotateX(Math.PI / 2);
      world.add(head);
      links.push({ ...e, curve, tube, pulse, head, t: Math.random() });
    });

    // Fit the graph's bounding sphere to the narrower of the two view angles,
    // so every table stays in frame from any orbit angle.
    const sphere = new THREE.Box3().setFromObject(world).getBoundingSphere(new THREE.Sphere());
    home.copy(sphere.center);
    const vHalf = THREE.MathUtils.degToRad(camera.fov / 2);
    const hHalf = Math.atan(Math.tan(vHalf) * camera.aspect);
    // A sphere fit is loose for long, thin graphs, so pull in to ~70% of it.
    const d = Math.max(16, (sphere.radius + 2) / Math.sin(Math.min(vHalf, hHalf)) * 0.7);
    const elev = THREE.MathUtils.degToRad(24);
    camera.position.set(home.x, home.y + d * Math.sin(elev), home.z + d * Math.cos(elev));
    focus.copy(home);
    controls.target.copy(home);
    controls.update();
    if (selected && nodes[selected]) select(selected); else applyHighlight();
  }

  function applyHighlight() {
    Object.entries(nodes).forEach(([name, n]) => {
      const related = !selected || name === selected || links.some(l => (l.from === selected && l.to === name) || (l.to === selected && l.from === name));
      n.body.material.emissiveIntensity = name === selected ? 0.35 : (name === hovered ? 0.18 : 0);
      n.body.material.opacity = related ? 1 : 0.35;
      n.body.material.depthWrite = related;
      n.label.element.classList.toggle('selected', name === selected);
      n.label.element.classList.toggle('dim', !related);
    });
    links.forEach(l => {
      const on = !selected || l.from === selected || l.to === selected;
      l.tube.material.opacity = on ? (selected ? 0.95 : 0.55) : 0.1;
      l.head.material.opacity = on ? 0.9 : 0.1;
      l.pulse.visible = on;
    });
  }

  function select(name) {
    selected = nodes[name] ? name : null;
    if (selected) {
      // Lean toward the table without losing the overview of its neighbours.
      focus.copy(home).lerp(nodes[selected].group.position, 0.35);
      controls.autoRotate = false;
    } else {
      focus.copy(home);
    }
    applyHighlight();
  }

  // Hover + click picking on the canvas.
  const ray = new THREE.Raycaster(), ptr = new THREE.Vector2();
  let downAt = null;
  function pick(ev) {
    const r = renderer.domElement.getBoundingClientRect();
    ptr.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ptr, camera);
    const hit = ray.intersectObjects(pickables, false)[0];
    return hit ? hit.object.userData.table : null;
  }
  renderer.domElement.addEventListener('pointermove', ev => {
    const t = pick(ev);
    if (t !== hovered) { hovered = t; renderer.domElement.style.cursor = t ? 'pointer' : 'grab'; applyHighlight(); }
  });
  renderer.domElement.addEventListener('pointerdown', ev => { downAt = [ev.clientX, ev.clientY]; });
  renderer.domElement.addEventListener('pointerup', ev => {
    if (!downAt || Math.hypot(ev.clientX - downAt[0], ev.clientY - downAt[1]) > 5) return; // it was a drag
    const t = pick(ev);
    if (t) { select(t); onSelect && onSelect(t); }
  });

  function resize() {
    const w = container.clientWidth, h = container.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    labels.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  const ro = new ResizeObserver(resize);
  ro.observe(container);
  resize();

  function recolor() {
    pal = palette();
    grid.material.color = pal.grid;
    Object.values(nodes).forEach(n => {
      n.body.material.color = pal.node; n.body.material.emissive = pal.accent;
      n.cap.material.color = pal.accent; n.cap.material.emissive = pal.accent;
      n.group.children.forEach(c => { if (c.geometry && c.geometry.type === 'PlaneGeometry') c.material.color = pal.nodeEdge; });
    });
    links.forEach(l => { l.tube.material.color = pal.link; l.head.material.color = pal.link; l.pulse.material.color = pal.teal; });
  }
  window.addEventListener('themechange', recolor);

  // Render loop - paused while off screen or the tab is hidden.
  let visible = true, raf = 0, last = performance.now();
  const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible) loop(); });
  io.observe(container);
  function loop() {
    cancelAnimationFrame(raf);
    if (!visible || document.hidden) return;
    raf = requestAnimationFrame(loop);
    const now = performance.now(), dt = Math.min((now - last) / 1000, 0.05);
    last = now;
    controls.target.lerp(focus, 0.06);
    controls.update();
    if (!REDUCED) links.forEach(l => {
      l.t = (l.t + dt * 0.35) % 1;
      l.pulse.position.copy(l.curve.getPoint(l.t));
    });
    else links.forEach(l => l.pulse.position.copy(l.curve.getPoint(0.5)));
    renderer.render(scene, camera);
    labels.render(scene, camera);
  }
  document.addEventListener('visibilitychange', () => { last = performance.now(); loop(); });

  build(schema);
  loop();

  return {
    ok: true,
    select,
    update: build,
    resetView() { selected = null; focus.copy(home); controls.autoRotate = !REDUCED; applyHighlight(); },
    /* Put the camera at a given angle around the graph (radians), keeping its
       distance and height. Used for frame-exact captures. */
    setAzimuth(a) {
      controls.autoRotate = false;
      const off = camera.position.clone().sub(controls.target);
      const r = Math.hypot(off.x, off.z);
      camera.position.set(controls.target.x + r * Math.sin(a), camera.position.y, controls.target.z + r * Math.cos(a));
      controls.update();
    },
    dispose() {
      cancelAnimationFrame(raf); ro.disconnect(); io.disconnect();
      window.removeEventListener('themechange', recolor);
      clear(); controls.dispose(); renderer.dispose();
      container.innerHTML = '';
    }
  };
}
