// The 3D body: shape from height, weight and sex, face from one picture, and a glow where something needs attention.
import * as T from "/web/vendor/three.module.min.js";

const COLOR = { act: 0xff5a4d, watch: 0xffb020, good: 0x35c98f, unknown: 0x8a97ad };
const ORDER = ["eyes", "nose", "throat", "head", "neck", "heart", "stomach", "back", "hands"];
// Where each part sits, as [x, height from 0 to 1, z in front of the body, glow size]
const SPOT = { head: [0, .985, .2, .75], eyes: [0, 0, 0, .62], nose: [0, 0, 0, .34], throat: [0, .853, .9, .5], neck: [.95, .815, .3, .95],
  heart: [.42, .725, 1.2, .75], stomach: [0, .615, 1.3, .95], back: [1.15, .1, .75, 1.0], hands: [0, 0, 0, .75] };

async function load() {
  const buf = await (await fetch("/web/body.bin")).arrayBuffer(), n = new DataView(buf).getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)));
  let at = 4 + n; const parts = {};
  for (const [name, p] of Object.entries(head.parts)) {
    const shapes = [];
    for (let i = 0; i < 6; i++) { shapes.push(new Int16Array(buf.slice(at, at + p.verts * 6))); at += p.verts * 6; }
    parts[name] = { shapes, index: new Uint16Array(buf.slice(at, at + p.tris * 6)), n: p.verts }; at += p.tris * 6;
  }
  return parts;
}
function weights({ sex, height_cm: h, weight_kg: w }) {
  const bmi = h && w ? w / (h / 100) ** 2 : 22.5, up = Math.min(1, Math.max(0, (bmi - 22.5) / 13)), down = Math.min(1, Math.max(0, (22.5 - bmi) / 6));
  const m = sex === "male" ? 1 : sex === "female" ? 0 : .5, by = [down, 1 - up - down, up];
  return [...by.map(v => v * (1 - m)), ...by.map(v => v * m)];
}
const blend = (part, w) => { const out = new Float32Array(part.n * 3); part.shapes.forEach((s, k) => { if (w[k]) for (let i = 0; i < out.length; i++) out[i] += s[i] * w[k] / 1000; }); return out; };

export async function createBody(box, { onPick, still }) {
  const renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(2, devicePixelRatio)); renderer.outputColorSpace = T.SRGBColorSpace;
  renderer.toneMapping = T.ACESFilmicToneMapping; renderer.toneMappingExposure = 1;
  box.prepend(renderer.domElement); renderer.domElement.setAttribute("aria-hidden", "true");
  const scene = new T.Scene(), camera = new T.PerspectiveCamera(26, 1, .1, 200), body = new T.Group(); scene.add(body);
  scene.add(new T.HemisphereLight(0xdfeaff, 0x33415c, 1.5));
  const light = (c, i, x, y, z) => { const l = new T.DirectionalLight(c, i); l.position.set(x, y, z); scene.add(l); };
  light(0xfff1e0, 2.2, 5, 9, 12); light(0x6aabf1, 2.6, -9, 6, -8); light(0x6aabf1, 1.4, 9, 2, -8);
  const u = { uTime: { value: 0 }, uFill: { value: -99 }, uBend: { value: 0 }, uNeck: { value: 0 },
    uSpot: { value: ORDER.map(() => new T.Vector4(0, -99, 0, 1)) }, uTint: { value: ORDER.map(() => new T.Vector4(0, 0, 0, 0)) } };
  const wrap = (mat, suit) => {
    mat.onBeforeCompile = s => {
      Object.assign(s.uniforms, u);
      s.vertexShader = s.vertexShader.replace("#include <common>", `#include <common>\nvarying vec3 vRest; uniform float uBend, uNeck;`)
        .replace("#include <begin_vertex>", `vec3 transformed = position; vRest = position;
          float k = smoothstep(uNeck - 2.6, uNeck + .4, position.y) * uBend; float dy = position.y - (uNeck - 2.2);
          transformed.z += sin(k) * dy; transformed.y -= (1. - cos(k)) * dy;`);
      s.fragmentShader = s.fragmentShader.replace("#include <common>", `#include <common>\nvarying vec3 vRest; uniform float uTime, uFill; uniform vec4 uSpot[${ORDER.length}], uTint[${ORDER.length}];`)
        .replace("#include <emissivemap_fragment>", `#include <emissivemap_fragment>
          ${suit ? `float wave = uFill + .07 * sin(vRest.x * 2.6 + uTime * 1.8) + .05 * sin(vRest.x * 4.3 - uTime * 1.3);
          float wet = smoothstep(wave + .04, wave - .04, vRest.y); diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.01, .27, .42), wet * .85);
          totalEmissiveRadiance += vec3(.0, .08, .14) * wet * .5 + vec3(.2, .7, .9) * smoothstep(.07, .0, abs(vRest.y - wave)) * .7;` : ""}
          for (int i = 0; i < ${ORDER.length}; i++) { float d = length((vRest - uSpot[i].xyz) / uSpot[i].w);
            float g = exp(-d * d * 2.2) * uTint[i].a * (.72 + .28 * sin(uTime * 2.6)); diffuseColor.rgb = mix(diffuseColor.rgb, uTint[i].rgb, min(1., g * 1.1)); totalEmissiveRadiance = mix(totalEmissiveRadiance, uTint[i].rgb * .75, min(1., g)); }`);
    };
    return mat;
  };
  const mats = { skin: wrap(new T.MeshStandardMaterial({ vertexColors: true, roughness: .78, side: T.DoubleSide })), eyes: wrap(new T.MeshStandardMaterial({ vertexColors: true, roughness: .25 })),
    suit: wrap(new T.MeshStandardMaterial({ color: 0x2b3f63, roughness: .62, metalness: .08 }), true),
    face: wrap(new T.MeshStandardMaterial({ color: 0x8c8c8c, emissive: 0x6e6e6e, roughness: .9, transparent: true, vertexColors: true, depthWrite: false })) };
  const parts = await load(), mesh = {};
  for (const k in parts) { const g = new T.BufferGeometry(); g.setIndex(new T.BufferAttribute(parts[k].index, 1)); mesh[k] = new T.Mesh(g, mats[k]); body.add(mesh[k]); }
  const anchor = {}, level = {}; let low = 0, high = 1, avatar = null, profile = {}, water = 0, face = null, eyeL, eyeR;

  function shape() {
    const w = weights(profile), skin = blend(parts.skin, w), suit = blend(parts.suit, w), eyes = blend(parts.eyes, w);
    low = Infinity; high = -Infinity;
    for (let i = 1; i < skin.length; i += 3) { low = Math.min(low, skin[i]); high = Math.max(high, skin[i]); }
    const top = high, base = low; for (let i = 1; i < suit.length; i += 3) low = Math.min(low, suit[i]);
    const H = top - base, sum = [[0, 0, 0, 0], [0, 0, 0, 0]];
    for (let i = 0; i < eyes.length; i += 3) { const s = sum[eyes[i] > 0 ? 1 : 0]; s[0] += eyes[i]; s[1] += eyes[i + 1]; s[2] += eyes[i + 2]; s[3]++; }
    [eyeR, eyeL] = sum.map(s => new T.Vector3(s[0] / s[3], s[1] / s[3], s[2] / s[3]));
    const eyeY = eyeL.y, gap = eyeL.x - eyeR.x;
    let nose = new T.Vector3(0, 0, -9), hand = new T.Vector3();
    for (let i = 0; i < skin.length; i += 3) {
      if (skin[i + 2] > nose.z && Math.abs(skin[i]) < .2 && skin[i + 1] < eyeY && skin[i + 1] > eyeY - gap * 1.2) nose.set(skin[i], skin[i + 1], skin[i + 2]);
      if (skin[i] > hand.x) hand.set(skin[i], skin[i + 1], skin[i + 2]);
    }
    const tone = new T.Color(avatar?.skin || "#c08a68"), hair = new T.Color(avatar?.hair || "#2a1f1a"), col = new Float32Array(skin.length), c = new T.Color();
    if (avatar) { tone.multiplyScalar(.66); const hsl = {}; hair.getHSL(hsl); hair.setHSL(hsl.h, hsl.s, Math.min(.3, hsl.l * .7)); }
    for (let i = 0; i < skin.length; i += 3) {
      const x = skin[i], y = skin[i + 1], z = skin[i + 2], line = eyeY + gap * 1.0 - Math.max(0, nose.z - gap * .75 - z) * 1.25;   // hairline drops towards the back
      const k = y > eyeY - gap * 1.15 ? T.MathUtils.smoothstep(y, line - .06, line + .1) * (Math.abs(x) > gap * 1.22 && y < eyeY + gap * .45 ? 0 : 1) : 0;
      c.copy(tone).lerp(hair, k); col.set([c.r, c.g, c.b], i);
      if (k > .5) { const f = 1 + .035 * k; skin[i] *= f; skin[i + 1] += .1 * k; skin[i + 2] = z + (z > 0 ? .06 : -.1) * k; }
    }
    const eyeCol = new Float32Array(eyes.length);
    for (let i = 0; i < eyes.length; i += 3) { const e = eyes[i] > 0 ? eyeL : eyeR, d = Math.hypot(eyes[i] - e.x, eyes[i + 1] - e.y), front = eyes[i + 2] > e.z;
      const v = front && d < .045 ? [.02, .02, .02] : front && d < .085 ? [.16, .09, .05] : [.85, .85, .83]; eyeCol.set(v, i); }
    if (face) { body.remove(face); face.geometry.dispose(); face = null; }
    if (avatar) buildFace(skin, nose, gap);
    const put = (k, pos, color) => { const g = mesh[k].geometry; g.setAttribute("position", new T.BufferAttribute(pos, 3)); if (color) g.setAttribute("color", new T.BufferAttribute(color, 3)); g.computeVertexNormals(); g.computeBoundingSphere(); };
    put("skin", skin, col); put("suit", suit); put("eyes", eyes, eyeCol); mesh.eyes.visible = !avatar;
    ORDER.forEach((p, i) => { const s = SPOT[p]; const v = p === "eyes" ? new T.Vector3(eyeL.x, eyeY, eyeL.z + .2) : p === "nose" ? nose.clone() : p === "hands" ? hand.clone().add(new T.Vector3(-.5, .3, 0)) : new T.Vector3(s[0], base + H * s[1], s[2]);
      anchor[p] = v; u.uSpot.value[i].set(p === "eyes" ? 0 : v.x, v.y, v.z, s[3]); });
    u.uNeck.value = base + H * .85; body.scale.setScalar(Math.min(1.25, Math.max(.8, (profile.height_cm || (high - low) * 10) / ((high - low) * 10))));
    fill(water);
  }
  function buildFace(skin, nose, gap) {
    const P = avatar.points, mid = (a, b) => P[a].map((v, i) => (v + P[b][i]) / 2), R = mid(33, 133), L = mid(362, 263);
    const roll = Math.atan2(L[1] - R[1], L[0] - R[0]), dist = Math.hypot(L[0] - R[0], L[1] - R[1]), k = gap / dist, cx = (L[0] + R[0]) / 2, cy = (L[1] + R[1]) / 2, co = Math.cos(-roll), si = Math.sin(-roll);
    const pos = new Float32Array(P.length * 3), uv = new Float32Array(P.length * 2), col = new Float32Array(P.length * 4), dz = nose.z + .05 + P[1][2] * k;
    P.forEach((p, i) => { const x = p[0] - cx, y = p[1] - cy; pos.set([(x * co - y * si) * k, eyeL.y - (x * si + y * co) * k, dz - p[2] * k], i * 3); uv.set([avatar.uv[i][0], 1 - avatar.uv[i][1]], i * 2); });
    const oval = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109].map(i => [pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]]);
    const edge = (x, y) => Math.min(...oval.map(o => Math.hypot(o[0] - x, o[1] - y)));
    P.forEach((_, i) => col.set([1, 1, 1, T.MathUtils.smoothstep(edge(pos[i * 3], pos[i * 3 + 1]), .02, gap * .42)], i * 4));
    // The plain face underneath moves back, so it never shows through
    const inside = (x, y) => { let r = false; for (let a = 0, b = oval.length - 1; a < oval.length; b = a++) if ((oval[a][1] > y) !== (oval[b][1] > y) && x < (oval[b][0] - oval[a][0]) * (y - oval[a][1]) / (oval[b][1] - oval[a][1]) + oval[a][0]) r = !r; return r; };
    for (let i = 0; i < skin.length; i += 3) if (skin[i + 1] > eyeL.y - gap * 3 && skin[i + 2] > nose.z - gap * 1.9 && inside(skin[i], skin[i + 1])) {
      const near = P.reduce((b, _, j) => { const d = (pos[j * 3] - skin[i]) ** 2 + (pos[j * 3 + 1] - skin[i + 1]) ** 2; return d < b[0] ? [d, pos[j * 3 + 2]] : b; }, [9, 9]);
      skin[i + 2] = Math.min(skin[i + 2], near[1] - .04 - .22 * T.MathUtils.smoothstep(edge(skin[i], skin[i + 1]), .05, gap * .5)); }
    const tri = avatar.triangles.flatMap(([a, b, c]) => { const X = i => pos[i * 3], Y = i => pos[i * 3 + 1]; return (X(b) - X(a)) * (Y(c) - Y(a)) - (Y(b) - Y(a)) * (X(c) - X(a)) > 0 ? [a, b, c] : [a, c, b]; });
    const g = new T.BufferGeometry(); g.setIndex(tri); g.setAttribute("position", new T.BufferAttribute(pos, 3)); g.setAttribute("uv", new T.BufferAttribute(uv, 2)); g.setAttribute("color", new T.BufferAttribute(col, 4)); g.computeVertexNormals();
    const tex = new T.TextureLoader().load(avatar.picture); tex.colorSpace = T.SRGBColorSpace; mats.face.map?.dispose(); mats.face.map = mats.face.emissiveMap = tex; mats.face.needsUpdate = true;
    face = new T.Mesh(g, mats.face); face.renderOrder = 2; body.add(face);
  }
  const fill = v => { water = v; u.uFill.value = v <= 0 ? -99 : low + (high - low) * (.04 + .8 * Math.min(1, v)); };

  // View: drag to turn, choose a part to move closer
  const view = { turn: 0, y: 0, dist: 30 }, goal = { turn: 0, y: 0, dist: 30 }; let drag = null, picked = null, moved = 0, bend = 0, alive = true, W = 0, H = 0;
  const home = () => { picked = null; goal.y = (low + high) / 2 * body.scale.y; goal.dist = Math.max((high - low) * body.scale.y * 2.38, 27 / Math.min(1, W / H || 1)); goal.turn = 0; };
  const el = renderer.domElement; el.style.touchAction = "pan-y";
  el.onpointerdown = e => { drag = [e.clientX, goal.turn]; moved = 0; el.setPointerCapture(e.pointerId); };
  el.onpointermove = e => { if (drag) { moved = Math.max(moved, Math.abs(e.clientX - drag[0])); goal.turn = drag[1] + (e.clientX - drag[0]) * .011; } };
  el.onpointerup = el.onpointercancel = () => { if (drag && moved < 4 && picked) { home(); onPick(null); } drag = null; };
  const resize = () => { W = box.clientWidth; H = box.clientHeight; if (!W || !H) return; renderer.setSize(W, H, false); camera.aspect = W / H; camera.updateProjectionMatrix(); if (!picked) home(); };
  const watch = new ResizeObserver(resize); watch.observe(box);

  const v = new T.Vector3();
  function where(p) {                                        // the same bend as in the shader, then onto the screen
    const a = anchor[p], k = T.MathUtils.smoothstep(a.y, u.uNeck.value - 2.6, u.uNeck.value + .4) * u.uBend.value, dy = a.y - (u.uNeck.value - 2.2);
    v.set(a.x, a.y - (1 - Math.cos(k)) * dy, a.z + Math.sin(k) * dy).applyMatrix4(body.matrixWorld).project(camera);
    return [(v.x + 1) / 2 * W, (1 - v.y) / 2 * H];
  }
  let last = 0; const listeners = [];
  function frame(t) {
    if (!alive) return; requestAnimationFrame(frame);
    if (document.hidden || !W || t - last < 30) return; const dt = Math.min(.1, (t - last) / 1000); last = t; u.uTime.value = still ? .6 : t / 1000;
    const e = still ? 1 : 1 - Math.exp(-dt * 5); for (const k in view) view[k] += (goal[k] - view[k]) * e;
    u.uBend.value += (bend - u.uBend.value) * (still ? 1 : 1 - Math.exp(-dt * 2));
    body.rotation.y = view.turn + (still || drag || picked ? 0 : Math.sin(t / 2600) * .16); camera.position.set(0, view.y + view.dist * .02, view.dist); camera.lookAt(0, view.y, 0);
    body.updateMatrixWorld(); renderer.render(scene, camera); listeners.forEach(f => f(where));
  }
  shape(); resize(); Object.assign(view, goal); requestAnimationFrame(frame);
  return {
    onFrame: f => listeners.push(f),
    update(d) {
      const next = JSON.stringify(d.profile); if (next !== JSON.stringify(profile)) { profile = d.profile; shape(); if (!picked) home(); }
      fill(d.water); d.parts.forEach(p => { level[p.part] = p.level; const i = ORDER.indexOf(p.part), c = new T.Color(COLOR[p.level]); u.uTint.value[i].set(c.r, c.g, c.b, p.level === "act" ? 1 : p.level === "watch" ? .8 : 0); });
    },
    face(a) { avatar = a; shape(); },
    slouch(on) { bend = on ? .34 : 0; },
    pick(p) { if (!p) return home(); picked = p; const a = anchor[p], close = ["eyes", "nose", "throat", "head"].includes(p); goal.y = (close ? a.y - .2 : a.y) * body.scale.y; goal.dist = close ? 9 : 19; goal.turn = p === "hands" ? -.5 : p === "neck" ? -.5 : 0; },
    destroy() { alive = false; watch.disconnect(); Object.values(mesh).forEach(m => m.geometry.dispose()); face?.geometry.dispose(); mats.face.map?.dispose(); renderer.dispose(); renderer.forceContextLoss(); el.remove(); },
  };
}
