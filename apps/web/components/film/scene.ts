// 首页影片的 3D 场景。画面只由进度 p（0–1）决定，所以往回滚就是倒放。
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { KINDS, METHODS, TESTS } from "./story";

const clamp = (x: number) => Math.min(1, Math.max(0, x));
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
const seg = (p: number, a: number, b: number) => ease(clamp((p - a) / (b - a)));
/** 固定的伪随机数，每次播放都一样 */
const rand = (n: number) => {
  const x = Math.sin(n * 127.1 + 11.7) * 43758.5453;
  return x - Math.floor(x);
};

const BOOK = { w: 2.1, h: 2.9, d: 0.46 };
const CARD = { w: 1.4, h: 1 };
const LEAVES = 11;
const FONT = '-apple-system, "PingFang SC", "Noto Sans SC", "Microsoft YaHei", sans-serif';

function paint(w: number, h: number, draw: (g: CanvasRenderingContext2D) => void) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  draw(c.getContext("2d")!);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

function rounded(w: number, h: number, r: number, depth: number, bevel = 0.012) {
  const s = new THREE.Shape();
  const [x, y] = [w / 2, h / 2];
  s.moveTo(-x + r, -y);
  s.lineTo(x - r, -y).quadraticCurveTo(x, -y, x, -y + r);
  s.lineTo(x, y - r).quadraticCurveTo(x, y, x - r, y);
  s.lineTo(-x + r, y).quadraticCurveTo(-x, y, -x, y - r);
  s.lineTo(-x, -y + r).quadraticCurveTo(-x, -y, -x + r, -y);
  const g = new THREE.ExtrudeGeometry(s, { depth, bevelEnabled: true, bevelSize: bevel, bevelThickness: bevel, bevelSegments: 3, curveSegments: 10 });
  g.translate(0, 0, -depth / 2);
  return g;
}

export function createScene(canvas: HTMLCanvasElement) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
  renderer.toneMapping = THREE.NeutralToneMapping;
  renderer.toneMappingExposure = 1;
  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  const env = pmrem.fromScene(new RoomEnvironment(), 0.03);
  scene.environment = env.texture;
  scene.environmentIntensity = 0.42;
  const key = new THREE.DirectionalLight("#ffffff", 1.75);
  key.position.set(3, 5, 6);
  scene.add(key);
  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 60);
  const world = new THREE.Group();
  scene.add(world);

  // —— 书 ——
  const book = new THREE.Group();
  world.add(book);
  const orange = new THREE.MeshPhysicalMaterial({ color: "#ff4d12", roughness: 0.42, clearcoat: 0.35, clearcoatRoughness: 0.4 });
  const paper = new THREE.MeshStandardMaterial({ color: "#f4f1ea", roughness: 0.9 });
  const slab = (x: number, z: number, parent: THREE.Object3D) => {
    const m = new THREE.Mesh(rounded(BOOK.w, BOOK.h, 0.07, 0.035), orange);
    m.position.set(x, 0, z);
    parent.add(m);
    return m;
  };
  slab(BOOK.w / 2, -BOOK.d / 2, book);
  const spine = new THREE.Mesh(rounded(BOOK.d + 0.05, BOOK.h, 0.05, 0.035), orange);
  spine.rotation.y = Math.PI / 2;
  spine.position.x = -0.005;
  book.add(spine);
  const edge = paint(64, 256, (g) => {
    g.fillStyle = "#f4f1ea";
    g.fillRect(0, 0, 64, 256);
    for (let i = 0; i < 64; i += 2) {
      g.fillStyle = `rgba(90,80,60,${0.08 + rand(i) * 0.16})`;
      g.fillRect(i, 0, 1, 256);
    }
  });
  const sideways = edge.clone();
  sideways.center.set(0.5, 0.5);
  sideways.rotation = Math.PI / 2;
  const edges = new THREE.MeshStandardMaterial({ map: edge, roughness: 0.95 });
  const ends = new THREE.MeshStandardMaterial({ map: sideways, roughness: 0.95 });
  const LINES = ["先问客户现在怎么解决", "再列出真正的替代方案", "找出只有你能做到的事", "换成客户在意的价值", "选出最在意的那群人", "放进他们熟悉的类别"];
  const pageText = (mirror: boolean) =>
    paint(720, 1000, (g) => {
      if (mirror) {
        g.translate(720, 0);
        g.scale(-1, 1);
      }
      g.fillStyle = "#faf8f3";
      g.fillRect(0, 0, 720, 1000);
      g.fillStyle = "#26231d";
      g.font = `600 44px ${FONT}`;
      g.fillText(mirror ? "它为什么有用" : "怎样说清一个产品", 80, 140);
      for (let i = 0; i < 17; i++) {
        const marked = i % 6 === 3;
        if (marked) {
          g.fillStyle = "#ffd60a";
          g.fillRect(74, 196 + i * 43, 430, 34);
        }
        g.fillStyle = marked ? "#26231d" : "#6b675f";
        g.font = `${marked ? 500 : 400} 25px ${FONT}`;
        g.fillText(LINES[(i + (mirror ? 2 : 0)) % 6] + (i % 3 ? "，" + LINES[(i * 5 + 1) % 6] : "。"), 80, 222 + i * 43);
      }
    });
  // 书页自己带一点光，黑底上才是白纸
  const glow = (map: THREE.Texture) => ({ emissiveMap: map, emissive: "#ffffff", emissiveIntensity: 0.32 });
  const front = pageText(false);
  const back = pageText(true);
  const block = new THREE.Mesh(new THREE.BoxGeometry(BOOK.w - 0.1, BOOK.h - 0.14, BOOK.d - 0.05), [edges, edges, ends, ends, new THREE.MeshStandardMaterial({ map: front, roughness: 0.9, ...glow(front) }), paper]);
  block.position.x = BOOK.w / 2 - 0.03;
  book.add(block);
  const hinge = new THREE.Group();
  hinge.position.z = BOOK.d / 2;
  book.add(hinge);
  slab(BOOK.w / 2, 0, hinge);
  const face = new THREE.Mesh(
    new THREE.PlaneGeometry(BOOK.w - 0.06, BOOK.h - 0.06),
    new THREE.MeshPhysicalMaterial({
      transparent: true,
      roughness: 0.35,
      clearcoat: 0.4,
      map: paint(1024, 1430, (g) => {
        g.fillStyle = "#fff";
        g.font = `700 330px ${FONT}`;
        g.fillText("一本", 74, 1000);
        g.fillText("好书", 74, 1330);
        g.fillStyle = "rgba(255,255,255,.92)";
        g.fillRect(90, 110, 200, 12);
      }),
    }),
  );
  face.position.set(BOOK.w / 2, 0, 0.034);
  hinge.add(face);

  const leaves = Array.from({ length: LEAVES }, () => {
    const geo = new THREE.PlaneGeometry(BOOK.w - 0.13, BOOK.h - 0.16, 18, 1);
    const group = new THREE.Group();
    group.add(new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ map: front, roughness: 0.92, ...glow(front) })), new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ map: back, roughness: 0.92, ...glow(back), side: THREE.BackSide })));
    group.position.z = BOOK.d / 2 - 0.02;
    book.add(group);
    return { geo, group };
  });
  function bend(geo: THREE.PlaneGeometry, turn: number, lift: number) {
    const pos = geo.attributes.position;
    const n = 18;
    const step = (BOOK.w - 0.13) / n;
    let x = 0;
    let z = lift;
    const angle = turn * Math.PI * 0.965;
    const curl = Math.sin(turn * Math.PI) * 1.05;
    for (let i = 0; i <= n; i++) {
      for (const row of [0, 1]) pos.setXYZ(row * (n + 1) + i, x, pos.getY(row * (n + 1) + i), z);
      const a = angle - curl * (i / n) + curl * 0.35;
      x += Math.cos(a) * step;
      z += Math.sin(a) * step;
    }
    pos.needsUpdate = true;
    geo.computeVertexNormals();
  }

  const shade = new THREE.Mesh(
    new THREE.PlaneGeometry(6, 2.4),
    new THREE.MeshBasicMaterial({
      transparent: true,
      depthWrite: false,
      toneMapped: false,
      map: paint(512, 256, (g) => {
        g.scale(1, 0.5);
        const r = g.createRadialGradient(256, 256, 10, 256, 256, 250);
        r.addColorStop(0, "rgba(0,0,0,.42)");
        r.addColorStop(0.45, "rgba(0,0,0,.14)");
        r.addColorStop(1, "rgba(0,0,0,0)");
        g.fillStyle = r;
        g.fillRect(0, 0, 512, 512);
      }),
    }),
  );
  shade.rotation.x = -Math.PI / 2;
  shade.position.y = -BOOK.h / 2 - 0.06;
  world.add(shade);

  // —— 248 条线索 ——
  const total = KINDS.reduce((n, k) => n + k.count, 0);
  const cards = new THREE.InstancedMesh(rounded(CARD.w, CARD.h, 0.15, 0.07), new THREE.MeshPhysicalMaterial({ roughness: 0.34, clearcoat: 0.5, clearcoatRoughness: 0.3 }), total);
  cards.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  cards.frustumCulled = false;
  world.add(cards);
  const items = KINDS.flatMap((k, kind) => Array.from({ length: k.count }, (_, i) => ({ kind, i })));
  const kept = new Map(METHODS.map((_, i) => [Math.round(((i + 0.5) * total) / METHODS.length), i]));
  const spectrum = METHODS.map((_, i) => {
    const t = i / (METHODS.length - 1);
    return new THREE.Color("#0a84ff").lerp(new THREE.Color(t < 0.5 ? "#7d3cff" : "#ff2d78"), t < 0.5 ? t * 2 : 1).lerp(new THREE.Color("#7d3cff"), t < 0.5 ? 0 : 1 - (t - 0.5) * 2);
  });
  const kindColor = KINDS.map((k) => new THREE.Color(k.color));
  const bandNames = KINDS.map((k) => {
    const m = new THREE.Mesh(
      new THREE.PlaneGeometry(1.5, 0.375),
      new THREE.MeshBasicMaterial({
        transparent: true,
        depthWrite: false,
        toneMapped: false,
        map: paint(640, 160, (g) => {
          g.fillStyle = "#fff";
          g.textAlign = "right";
          g.textBaseline = "middle";
          g.font = `600 76px ${FONT}`;
          g.fillText(String(k.count), 620, 84);
          const w = g.measureText(String(k.count)).width;
          g.fillStyle = "rgba(255,255,255,.72)";
          g.font = `500 60px ${FONT}`;
          g.fillText(k.name, 596 - w, 86);
        }),
      }),
    );
    world.add(m);
    return m;
  });
  const names = METHODS.map((name) => {
    const m = new THREE.Mesh(
      new THREE.PlaneGeometry(CARD.w, CARD.h),
      new THREE.MeshBasicMaterial({
        transparent: true,
        depthWrite: false,
        toneMapped: false,
        map: paint(560, 400, (g) => {
          g.fillStyle = "#fff";
          g.font = `600 66px ${FONT}`;
          const rows = name.length > 6 ? [name.slice(0, Math.ceil(name.length / 2)), name.slice(Math.ceil(name.length / 2))] : [name];
          rows.forEach((r, i) => g.fillText(r, 52, 338 - (rows.length - 1 - i) * 82));
        }),
      }),
    );
    m.matrixAutoUpdate = false;
    world.add(m);
    return m;
  });

  // —— 合成的 Skill：15 层方法，前面盖一块面板 ——
  const cube = new THREE.Group();
  world.add(cube);
  const S = 2.1;
  const plate = new THREE.Mesh(rounded(S, S, 0.47, 0.12, 0.03), new THREE.MeshPhysicalMaterial({ color: "#0a6cff", roughness: 0.2, clearcoat: 1, clearcoatRoughness: 0.12, transparent: true }));
  const mark = new THREE.Mesh(
    new THREE.PlaneGeometry(S, S),
    new THREE.MeshBasicMaterial({
      transparent: true,
      depthWrite: false,
      toneMapped: false,
      map: paint(1024, 1024, (g) => {
        g.fillStyle = "#fff";
        g.textAlign = "center";
        g.textBaseline = "middle";
        g.font = `700 600px ${FONT}`;
        g.fillText("技", 512, 540);
      }),
    }),
  );
  mark.position.z = 0.095;
  plate.add(mark);
  cube.add(plate);

  // —— 74 道触发题，过一道亮一颗 ——
  const dots = new THREE.InstancedMesh(new THREE.SphereGeometry(0.052, 14, 10), new THREE.MeshBasicMaterial({ toneMapped: false }), TESTS);
  dots.frustumCulled = false;
  world.add(dots);
  const [grey, green] = [new THREE.Color("#48484a"), new THREE.Color("#30d158")];

  const at = new THREE.Vector3();
  const to = new THREE.Vector3();
  const spin = new THREE.Euler();
  const quat = new THREE.Quaternion();
  const size = new THREE.Vector3();
  const matrix = new THREE.Matrix4();
  const color = new THREE.Color();
  const cubeMatrix = new THREE.Matrix4();
  let aspect = 1;
  let tall = false;

  function resize(w: number, h: number) {
    aspect = w / h;
    tall = aspect < 0.8;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, tall ? 2 : 1.75));
    renderer.setSize(w, h, false);
    camera.aspect = aspect;
    camera.updateProjectionMatrix();
  }

  function render(p: number, px: number, py: number) {
    const open = seg(p, 0.08, 0.25);
    const burst = seg(p, 0.24, 0.31);
    const sort = clamp((p - 0.43) / 0.15);
    const stack = clamp((p - 0.615) / 0.13);
    const close = seg(p, 0.715, 0.765);
    const test = clamp((p - 0.785) / 0.12);
    const leave = seg(p, 0.945, 1);

    // 镜头：竖屏离远一点
    const far = tall ? 1.32 : aspect < 1.25 ? 1.2 : 1;
    camera.position.set(0, lerp(0.5, 0.05, open), lerp(9.6, 8.4, open) * far + burst * 1.3 - seg(p, 0.7, 0.8) * 1.1);
    camera.lookAt(0, tall ? lerp(0.5, 0.05, open) : lerp(0.5, 0.04, open), 0);

    // 书
    const sink = seg(p, 0.27, 0.36);
    book.visible = shade.visible = sink < 1;
    if (book.visible) {
      const show = 1 - open;
      book.position.set(lerp(-BOOK.w / 2, 0, open) + show * 0.05, -sink * 5, -sink * 2);
      book.rotation.set(lerp(0.05, 0.62, open) + py * 0.06 * show, lerp(-0.5, 0, open) + px * 0.28 * show, 0);
      const k = lerp(tall ? 0.92 : 0.76, tall ? 0.62 : 0.94, open);
      book.scale.setScalar(k);
      hinge.rotation.y = -open * Math.PI * 0.985;
      leaves.forEach((leaf, i) => {
        const turn = seg(p, 0.1 + i * 0.0085, 0.2 + i * 0.0085);
        leaf.group.visible = turn > 0.002;
        if (leaf.group.visible) bend(leaf.geo, turn, lerp(-i * 0.006, 0.03 + i * 0.006, turn));
      });
      (shade.material as THREE.MeshBasicMaterial).opacity = (1 - open) * 0.9;
    }

    // 卡片合成后的整块，跟着转一圈
    const turnAll = seg(p, 0.77, 0.93) * Math.PI * 2;
    const breathe = 1 - leave * 0.22;
    cube.position.set(0, lerp(0, -0.1, leave), 0);
    cube.rotation.set(0.1 + py * 0.08, lerp(-0.62, -0.42, close) + turnAll + px * 0.2, 0);
    cube.scale.setScalar((tall ? 0.68 : 0.94) * breathe);
    cube.updateMatrix();
    cubeMatrix.copy(cube.matrix);
    plate.visible = close > 0;
    plate.position.z = lerp(3.2, 0.72, close);
    (plate.material as THREE.MeshPhysicalMaterial).opacity = clamp(close * 2.5);
    (mark.material as THREE.MeshBasicMaterial).opacity = clamp(close * 2.5);

    // 线索卡
    const rows = tall ? 6 : 3;
    const [gx, gy, cw] = tall ? [0.19, 0.135, 0.118] : [0.262, 0.187, 0.166];
    const gap = tall ? 0.1 : 0.15;
    const high = KINDS.length * rows * gy + (KINDS.length - 1) * gap;
    const wide = Math.ceil(Math.max(...KINDS.map((k) => k.count)) / rows) * gx;
    const left = -wide / 2 + (tall ? 0.36 : 0.55);
    const pan = tall ? 0 : lerp(0.18, -0.12, clamp((p - 0.3) / 0.14));
    cards.visible = burst > 0;
    const bandTop = (kind: number) => high / 2 - kind * (rows * gy + gap) - 0.06 - (tall ? 0.24 : 0);
    if (cards.visible) {
      items.forEach(({ kind, i }, n) => {
        const r = rand(n);
        const go = seg(p, 0.245 + r * 0.05, 0.315 + r * 0.055);
        const col = Math.floor(i / rows);
        const wall = to.set(left + col * gx + pan, bandTop(kind) - (i % rows) * gy, 0);
        // 从书页里飞出来，绕一道弧线
        const arc = Math.sin(go * Math.PI);
        at.set(lerp((r - 0.5) * 2.6, wall.x, go) + arc * (rand(n + 9) - 0.5) * 5, lerp(-0.5, wall.y, go) + arc * (rand(n + 5) - 0.45) * 1.5, lerp(0.2, wall.z, go) + arc * rand(n + 3) * 3.6);
        spin.set((1 - go) * (r - 0.5) * 7, (1 - go) * (rand(n + 1) - 0.5) * 9, (1 - go) * (rand(n + 2) - 0.5) * 4);
        size.set(cw, cw, cw).multiplyScalar(clamp(go * 5));
        color.copy(kindColor[kind]);
        const m = kept.get(n);
        if (m === undefined) {
          const f = clamp((sort - rand(n + 7) * 0.4) / 0.55);
          at.y -= f * f * 7;
          at.z += f * (rand(n + 4) - 0.3) * 1.5;
          spin.x += f * (r - 0.5) * 8;
          spin.z += f * (rand(n + 6) - 0.5) * 6;
          color.multiplyScalar(1 - f * 0.55);
          if (f >= 1) size.setScalar(0);
        } else {
          const g = ease(clamp((sort - 0.1 - m * 0.018) / 0.6));
          const cols = tall ? 3 : 5;
          const [sx, sy, k] = tall ? [0.98, 0.73, 0.66] : [1.3, 0.96, 0.88];
          to.set((m % cols) * sx - ((cols - 1) * sx) / 2, (((METHODS.length / cols - 1) * sy) / 2 - Math.floor(m / cols) * sy) - 0.08, 0.6);
          at.lerp(to, g);
          at.z += Math.sin(g * Math.PI) * 1.6;
          size.setScalar(lerp(size.x, k, g));
          color.lerp(spectrum[m], g);
          const s = ease(clamp((stack - m * 0.022) / 0.66));
          if (s > 0) {
            // 目标：整块里的第 m 层
            at.applyMatrix4(matrix.copy(cubeMatrix).invert());
            at.lerp(to.set(0, 0, -0.72 + m * 0.095), s);
            at.x += Math.sin(s * Math.PI) * (m % 2 ? 1.1 : -1.1);
            size.lerp(to.set(S / CARD.w / cube.scale.x, S / CARD.h / cube.scale.x, 1).multiplyScalar(cube.scale.x), s);
            quat.setFromEuler(spin.set(0, Math.sin(s * Math.PI) * 0.9, 0));
            matrix.compose(at, quat, size).premultiply(cubeMatrix);
            // 展开阶段要正对镜头，合拢后才跟着整块转
            if (s < 1) {
              const [tp, tq, ts] = [new THREE.Vector3(), new THREE.Quaternion(), new THREE.Vector3()];
              matrix.decompose(tp, tq, ts);
              matrix.compose(tp, new THREE.Quaternion().slerp(tq, s), size.clone().multiplyScalar(lerp(1, cube.scale.x, s)));
            }
            cards.setMatrixAt(n, matrix);
            cards.setColorAt(n, color);
            names[m].matrix.copy(matrix).multiply(new THREE.Matrix4().makeTranslation(0, 0, 0.056));
            (names[m].material as THREE.MeshBasicMaterial).opacity = clamp(1 - s * 3);
            return;
          }
          names[m].matrix.compose(to.copy(at).setZ(at.z + 0.06), quat.setFromEuler(spin), size);
          (names[m].material as THREE.MeshBasicMaterial).opacity = clamp(g * 3 - 2);
        }
        cards.setMatrixAt(n, matrix.compose(at, quat.setFromEuler(spin), size));
        cards.setColorAt(n, color);
      });
      cards.instanceMatrix.needsUpdate = true;
      if (cards.instanceColor) cards.instanceColor.needsUpdate = true;
    }
    names.forEach((m) => (m.visible = cards.visible && (m.material as THREE.MeshBasicMaterial).opacity > 0.01));
    const label = clamp((p - 0.34) / 0.03) * (1 - clamp((p - 0.43) / 0.03));
    bandNames.forEach((m, kind) => {
      m.visible = label > 0;
      m.scale.setScalar(tall ? 0.76 : 0.86);
      m.position.set(left + pan - (tall ? 0.66 : 0.8), bandTop(kind) - ((rows - 1) * gy) / 2, 0.02);
      (m.material as THREE.MeshBasicMaterial).opacity = label;
    });

    // 考试
    const ring = clamp((p - 0.765) / 0.025) * (1 - leave);
    dots.visible = ring > 0;
    if (dots.visible) {
      const R = tall ? 1.18 : 2.1;
      for (let i = 0; i < TESTS; i++) {
        const a = (i / TESTS) * Math.PI * 2 - Math.PI / 2 + p * 1.4;
        const done = clamp(test * (TESTS + 4) - i);
        at.set(Math.cos(a) * R, Math.sin(a) * 0.62 - 0.02, Math.sin(a) * -R);
        size.setScalar(ring * (1 + Math.sin(done * Math.PI) * 1.6) * (done >= 1 ? 1.15 : 0.8));
        dots.setMatrixAt(i, matrix.compose(at, quat.identity(), size));
        dots.setColorAt(i, color.copy(grey).lerp(green, done));
      }
      dots.instanceMatrix.needsUpdate = true;
      if (dots.instanceColor) dots.instanceColor.needsUpdate = true;
    }
    world.position.y = tall ? -0.3 : -0.42;
    renderer.render(scene, camera);
  }

  function dispose() {
    scene.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose();
      for (const x of Array.isArray(m.material) ? m.material : m.material ? [m.material] : []) {
        (x as THREE.MeshStandardMaterial).map?.dispose();
        x.dispose();
      }
    });
    env.dispose();
    pmrem.dispose();
    renderer.dispose();
  }
  return { resize, render, dispose };
}
