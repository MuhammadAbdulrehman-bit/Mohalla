import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { AgentSnapshot } from "./types";

// 3D town ported from Mohalla_3D_Town.html (the uploaded design), with the
// fake in-browser economy removed: figures, colours and positions are
// driven by the FastAPI /state snapshot, and clicking a figure or a shop
// reports back to React. No simulation happens here — the engine is the
// only source of truth, this is an observer.

export type Pick =
  | { kind: "agent"; roleKey: string }
  | { kind: "building"; key: string; name: string };

const GROUP_COLORS: Record<string, number> = {
  biz: 0xe0a93b, landlord: 0x8e5fb0, pub: 0x3f7fd0,
  sal: 0x2fa58f, low: 0xe0713b, vul: 0xe07aa8,
};

export function groupOf(roleKey: string): string {
  if (roleKey.startsWith("landlord")) return "landlord";
  if (["grocery_owner", "bakery_owner", "hardware_owner", "pharmacist", "tea_stall_owner"].includes(roleKey)) return "biz";
  if (["police_officer", "doctor", "nurse"].includes(roleKey)) return "pub";
  if (["teacher", "accountant"].includes(roleKey)) return "sal";
  if (["student", "pensioner"].includes(roleKey)) return "vul";
  return "low";
}

const pol = (r: number, deg: number): [number, number] => [
  r * Math.sin((deg * Math.PI) / 180),
  -r * Math.cos((deg * Math.PI) / 180),
];

// Where each role stands: at its workplace. Roles without a building
// stand near the plaza / house lanes. Jitter is deterministic per agent.
const WORKPLACE: Record<string, string> = {
  grocery_owner: "grocery", bakery_owner: "bakery", hardware_owner: "hardware",
  pharmacist: "pharmacy", tea_stall_owner: "tea", police_officer: "police",
  doctor: "clinic", nurse: "clinic", teacher: "school", accountant: "school",
  factory_worker_1: "factory", factory_worker_2: "factory", factory_worker_3: "factory",
  day_laborer: "factory", student: "school",
  landlord_1: "vil0", landlord_2: "vil1",
};

interface Figure {
  group: THREE.Group;
  anchor: THREE.Vector3;
  phase: number;
  roleKey: string;
  bodyMat: THREE.MeshStandardMaterial;
  headMat: THREE.MeshStandardMaterial;
  baseColor: number;
}

export class Town {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private raycaster = new THREE.Raycaster();
  private pickables: THREE.Object3D[] = [];
  private figures = new Map<string, Figure>();
  private buildings = new Map<string, THREE.Vector3>();
  private ring: THREE.Mesh;
  private raf = 0;
  private clock = new THREE.Clock();
  private onPick: (pick: Pick) => void;
  private onClock?: (hhmm: string) => void;
  private sun!: THREE.DirectionalLight;
  private hemi!: THREE.HemisphereLight;
  private phase = 0.3; // visual day/night cycle, like Mohalla_new_UI.html
  private focusGoal: { target: THREE.Vector3; camera: THREE.Vector3 } | null = null;

  constructor(canvas: HTMLCanvasElement, onPick: (pick: Pick) => void,
              onClock?: (hhmm: string) => void) {
    this.onPick = onPick;
    this.onClock = onClock;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    this.renderer.shadowMap.enabled = true;
    this.camera = new THREE.PerspectiveCamera(48, 1, 0.5, 400);
    this.camera.position.set(0, 62, 78);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.maxPolarAngle = Math.PI / 2.15;
    this.controls.minDistance = 6;
    this.controls.maxDistance = 160;
    this.scene.background = new THREE.Color(0x9fd2ff);

    this.sun = new THREE.DirectionalLight(0xffffff, 1.6);
    this.sun.position.set(50, 80, 30);
    this.sun.castShadow = true;
    Object.assign(this.sun.shadow.camera, { left: -75, right: 75, top: 75, bottom: -75, far: 260 });
    this.sun.shadow.mapSize.set(2048, 2048);
    this.hemi = new THREE.HemisphereLight(0xcfe4ff, 0x4d6140, 0.9);
    this.scene.add(this.sun, this.hemi);

    this.buildTown();
    this.ring = new THREE.Mesh(
      new THREE.TorusGeometry(0.85, 0.08, 8, 28),
      new THREE.MeshStandardMaterial({ color: 0xffffff, emissive: 0xffffff }),
    );
    this.ring.rotation.x = Math.PI / 2;
    this.ring.position.y = 0.12;
    this.ring.visible = false;
    this.scene.add(this.ring);

    canvas.addEventListener("pointerdown", this.handlePick);
    this.resize();
    window.addEventListener("resize", this.resize);
    this.loop();
  }

  dispose() {
    cancelAnimationFrame(this.raf);
    window.removeEventListener("resize", this.resize);
    this.controls.dispose();
    this.renderer.dispose();
  }

  resize = () => {
    const parent = this.renderer.domElement.parentElement;
    const w = parent?.clientWidth || window.innerWidth;
    const h = parent?.clientHeight || window.innerHeight;
    this.renderer.setSize(w, h, false);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  };

  private mat(color: number) {
    return new THREE.MeshStandardMaterial({ color });
  }

  private mesh(geo: THREE.BufferGeometry, color: number, x: number, y: number, z: number, shadow = true) {
    const m = new THREE.Mesh(geo, this.mat(color));
    m.position.set(x, y, z);
    m.castShadow = shadow;
    m.receiveShadow = true;
    this.scene.add(m);
    return m;
  }

  private label(text: string, x: number, y: number, z: number, scale = 1) {
    const c = document.createElement("canvas");
    c.width = 256; c.height = 64;
    const g = c.getContext("2d")!;
    g.fillStyle = "rgba(18,24,26,.8)";
    g.fillRect(0, 8, 256, 48);
    g.fillStyle = "#fff";
    g.font = "bold 25px system-ui,sans-serif";
    g.textAlign = "center";
    g.fillText(text, 128, 42);
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({
      map: new THREE.CanvasTexture(c), transparent: true,
    }));
    sp.position.set(x, y, z);
    sp.scale.set(7 * scale, 1.75 * scale, 1);
    this.scene.add(sp);
  }

  private road(pts: [number, number][], close = false) {
    const n = close ? pts.length : pts.length - 1;
    for (let i = 0; i < n; i++) {
      const p = pts[i], q = pts[(i + 1) % pts.length];
      const dx = q[0] - p[0], dz = q[1] - p[1], len = Math.hypot(dx, dz);
      const m = this.mesh(new THREE.BoxGeometry(3.2, 0.06, len), 0x4b4f52,
        (p[0] + q[0]) / 2, 0.03, (p[1] + q[1]) / 2, false);
      m.rotation.y = Math.atan2(dx, dz);
    }
  }

  private building(key: string, name: string, x: number, z: number,
                   w: number, d: number, h: number, color: number, facing: number, showLabel = true) {
    const g = new THREE.Group();
    g.position.set(x, 0, z);
    g.rotation.y = facing;
    this.scene.add(g);
    const body = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), this.mat(color));
    body.position.y = h / 2;
    body.castShadow = body.receiveShadow = true;
    body.userData.pick = { kind: "building", key, name } satisfies Pick;
    const roof = new THREE.Mesh(new THREE.BoxGeometry(w + 0.5, 0.4, d + 0.5), this.mat(0x3a3d3f));
    roof.position.y = h + 0.2;
    roof.castShadow = true;
    g.add(body, roof);
    this.pickables.push(body);
    if (showLabel) this.label(name, x, h + 2.3, z);
    const o = d / 2 + 1.6;
    this.buildings.set(key, new THREE.Vector3(x + Math.sin(facing) * o, 0, z + Math.cos(facing) * o));
  }

  private buildTown() {
    const ground = this.mesh(new THREE.PlaneGeometry(190, 130), 0x86a867, 0, 0, 0, false);
    ground.rotation.x = -Math.PI / 2;

    const ring = [0, 45, 90, 135, 180, 225, 270, 315].map((d) => pol(15, d));
    this.road(ring, true);
    ring.filter((_, i) => i % 2 === 0).forEach((r) => this.road([[0, 0], r]));
    this.road([-55, -40, -20, 0, 20, 40, 55].map((d) => pol(21.5, d)));
    this.road([-50, -35, -12, 0, 12, 30].map((d) => pol(21.5, 180 - d)));
    this.road([ring[6], [-23, 2], [-30, 0], [-35.7, 0]]);
    this.road([[-23, 2], [-27, 8], [-27, 14], [-27, 22]]);
    this.road([ring[2], [23, -4], [30, -10], [35.7, -14]]);
    this.road([[23, -4], [27, 4], [27, 12], [27, 20]]);
    this.road([ring[3], [20, 20], [28, 28]]);

    const plaza = this.mesh(new THREE.CircleGeometry(7, 32), 0xb7b09f, 0, 0.05, 0, false);
    plaza.rotation.x = -Math.PI / 2;
    this.mesh(new THREE.CylinderGeometry(1.8, 2, 0.7, 16), 0x9aa3a8, 0, 0.35, 0);
    this.mesh(new THREE.CylinderGeometry(1.5, 1.5, 0.75, 16), 0x4aa3d8, 0, 0.37, 0, false);
    this.label("Plaza", 0, 4.2, 0, 0.7);
    const pond = this.mesh(new THREE.CircleGeometry(6, 24), 0x4aa3d8, -24, 0.05, -38, false);
    pond.rotation.x = -Math.PI / 2;

    // Five shops on the market arc, facing the plaza.
    const shops: [string, string, number, number][] = [
      ["tea", "Tea stall", -40, 0xd98a3d], ["grocery", "Grocery", -20, 0x5aa05a],
      ["bakery", "Bakery", 0, 0xe0b070], ["hardware", "Hardware", 20, 0x7a8793],
      ["pharmacy", "Pharmacy", 40, 0xd9e4e0],
    ];
    for (const [key, name, deg, color] of shops) {
      const p = pol(26, deg);
      this.building(key, name, p[0], p[1], 4.2, 5, 3.6, color, (-deg * Math.PI) / 180);
    }
    // Civic arc + factory.
    const civic: [string, string, number, number, number, number, number][] = [
      ["clinic", "Clinic", -35, 5, 5, 4, 0xe8eeee],
      ["police", "Police", -12, 4.4, 5, 3.6, 0x3f5f9a],
      ["school", "School and office", 12, 6, 5, 4, 0xc9a46a],
    ];
    for (const [key, name, deg, w, d, h, color] of civic) {
      const p = pol(26, 180 - deg);
      this.building(key, name, p[0], p[1], w, d, h, color, ((deg + 180) * Math.PI) / 180);
    }
    this.building("factory", "Factory", 34, 34, 8, 6, 5, 0x8a7f78, (-3 * Math.PI) / 4);
    this.mesh(new THREE.CylinderGeometry(0.6, 0.8, 4.5, 8), 0x6e5e58, 37.5, 7, 35);

    // Colonies: landlord villas, apartment blocks, house lanes.
    this.building("vil0", "Landlord 1 villa", -30, -9, 6, 5, 4.2, 0xa86a8c, 0, false);
    this.building("vil1", "Landlord 2 villa", 31, -18, 6, 5, 4.2, 0x8c6aa8, 0, false);
    const colonies = [
      { n: "A", x: -40, z: 0, f: Math.PI / 2, houses: [[-31, 9], [-23, 9], [-31, 18], [-23, 18]], lx: -27, lz: 13 },
      { n: "B", x: 40, z: -14, f: -Math.PI / 2, houses: [[31, 4], [23, 4], [31, 13], [23, 13]], lx: 27, lz: 8 },
    ];
    colonies.forEach((c, ci) => {
      this.building(`apt${ci}`, `Colony ${c.n} apartments`, c.x, c.z, 12, 6, 9,
        ci ? 0x6d86b5 : 0xb5896d, c.f);
      for (const [hx, hz] of c.houses) {
        const body = this.mesh(new THREE.BoxGeometry(4, 3, 4), 0xcfc9bd, hx, 1.5, hz);
        body.userData.pick = { kind: "building", key: `house-${hx}-${hz}`, name: `Colony ${c.n} house` } satisfies Pick;
        this.pickables.push(body);
        const roof = this.mesh(new THREE.ConeGeometry(3.3, 2, 4), 0x59504a, hx, 4, hz);
        roof.rotation.y = Math.PI / 4;
      }
      this.label(`Colony ${c.n} houses`, c.lx, 7, c.lz, 0.85);
    });

    // Trees, deterministic so the town looks the same on every load.
    let seed = 42;
    const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
    for (let placed = 0, tries = 0; placed < 36 && tries < 600; tries++) {
      const x = -80 + rnd() * 160, z = -45 + rnd() * 95;
      if (Math.hypot(x, z) < 10 || Math.hypot(x + 24, z + 38) < 9) continue;
      if ([...this.buildings.values()].some((b) => Math.hypot(b.x - x, b.z - z) < 7)) continue;
      this.mesh(new THREE.CylinderGeometry(0.25, 0.3, 1.6, 6), 0x6b4a2f, x, 0.8, z);
      this.mesh(new THREE.ConeGeometry(1.4, 3.4, 7), 0x2f6b3a, x, 3, z);
      placed++;
    }
  }

  /** Sync figures with the latest /state agents. */
  setAgents(agents: AgentSnapshot[]) {
    const seen = new Set<string>();
    agents.forEach((agent, i) => {
      seen.add(agent.role_key);
      let fig = this.figures.get(agent.role_key);
      if (!fig) {
        const g = new THREE.Group();
        const bodyMat = this.mat(GROUP_COLORS[groupOf(agent.role_key)]);
        const body = new THREE.Mesh(
          new THREE.CylinderGeometry(0.34, 0.42, 1.1, 10), bodyMat,
        );
        body.position.y = 0.55;
        const headMat = this.mat(0xf0c8a0);
        const head = new THREE.Mesh(new THREE.SphereGeometry(0.3, 12, 10), headMat);
        head.position.y = 1.4;
        body.castShadow = head.castShadow = true;
        body.userData.pick = head.userData.pick =
          { kind: "agent", roleKey: agent.role_key } satisfies Pick;
        g.add(body, head);
        if (agent.role_key.startsWith("landlord")) g.scale.setScalar(1.25);
        this.scene.add(g);
        this.pickables.push(body, head);
        fig = { group: g, anchor: new THREE.Vector3(), phase: i * 1.7,
                roleKey: agent.role_key, bodyMat, headMat,
                baseColor: GROUP_COLORS[groupOf(agent.role_key)] };
        this.figures.set(agent.role_key, fig);
      }
      const door = this.buildings.get(WORKPLACE[agent.role_key] ?? "");
      const jitter = ((i * 37) % 5 - 2) * 0.9;
      fig.anchor.copy(door ?? new THREE.Vector3(jitter * 2, 0, 9 + jitter));
      fig.anchor.x += jitter;
      fig.anchor.z += ((i * 53) % 5 - 2) * 0.7;
      fig.group.visible = agent.status === "alive" || agent.status === "arrested";
      fig.bodyMat.emissive.set(agent.is_ill ? 0x1d7a2c : 0x000000);
      fig.headMat.color.set(agent.patience <= 25 ? 0xd9605a : 0xf0c8a0);
      fig.group.position.copy(fig.anchor);
    });
    for (const [key, fig] of this.figures) {
      if (!seen.has(key)) fig.group.visible = false;
    }
  }

  /** Zoom the camera in on one agent (On map button). */
  focusAgent(roleKey: string) {
    const fig = this.figures.get(roleKey);
    if (!fig) return;
    const p = fig.group.position;
    this.focusGoal = {
      target: new THREE.Vector3(p.x, 1, p.z),
      camera: new THREE.Vector3(p.x, 13, p.z + 17),
    };
    // Start moving immediately so the zoom is visible even if the
    // Town tab was hidden when On map was clicked.
    this.controls.target.copy(this.focusGoal.target);
    this.select(roleKey);
  }

  select(roleKey: string | null) {
    const fig = roleKey ? this.figures.get(roleKey) : undefined;
    this.ring.visible = !!fig;
    if (fig) this.ring.position.set(fig.group.position.x, 0.12, fig.group.position.z);
  }

  private handlePick = (ev: PointerEvent) => {
    const rect = (ev.target as HTMLCanvasElement).getBoundingClientRect();
    const mouse = new THREE.Vector2(
      ((ev.clientX - rect.left) / rect.width) * 2 - 1,
      -((ev.clientY - rect.top) / rect.height) * 2 + 1,
    );
    this.raycaster.setFromCamera(mouse, this.camera);
    const hit = this.raycaster.intersectObjects(this.pickables, false)[0];
    const pick = hit?.object.userData.pick as Pick | undefined;
    if (pick) this.onPick(pick);
  };

  private loop = () => {
    this.raf = requestAnimationFrame(this.loop);
    const t = this.clock.getElapsedTime();
    // Day/night cycle (visual only, 24s per cycle like the design file).
    this.phase = (this.phase + 0.0007) % 1;
    const a = 2 * Math.PI * (this.phase - 0.25);
    const sh = Math.sin(a);
    const dl = Math.max(0, Math.min(1, (sh + 0.25) / 0.6));
    this.sun.position.set(55 * Math.cos(a), 10 + 50 * Math.max(sh, 0.1), 28);
    this.sun.intensity = 0.25 + Math.max(sh, 0) * 1.5;
    this.hemi.intensity = 0.25 + 0.65 * dl;
    this.scene.background = new THREE.Color(0x0b1224).lerp(new THREE.Color(0x9fd2ff), dl);
    if (this.onClock && Math.floor(t * 2) !== Math.floor((t - 0.016) * 2)) {
      const hh = this.phase * 24;
      this.onClock(`${String(Math.floor(hh)).padStart(2, "0")}:${String(Math.floor((hh % 1) * 60)).padStart(2, "0")}`);
    }
    // Gentle idle wander around each agent's workplace anchor. Visual
    // only — positions are not simulation state.
    for (const fig of this.figures.values()) {
      if (!fig.group.visible) continue;
      fig.group.position.x = fig.anchor.x + Math.sin(t * 0.35 + fig.phase) * 1.1;
      fig.group.position.z = fig.anchor.z + Math.cos(t * 0.28 + fig.phase) * 1.1;
      fig.group.position.y = Math.abs(Math.sin(t * 2.2 + fig.phase)) * 0.08;
    }
    if (this.ring.visible) {
      const sel = [...this.figures.values()].find(
        (f) => Math.hypot(f.group.position.x - this.ring.position.x,
                          f.group.position.z - this.ring.position.z) < 2.5,
      );
      if (sel) this.ring.position.set(sel.group.position.x, 0.12, sel.group.position.z);
    }
    if (this.focusGoal) {
      this.controls.target.lerp(this.focusGoal.target, 0.07);
      this.camera.position.lerp(this.focusGoal.camera, 0.07);
      if (this.camera.position.distanceTo(this.focusGoal.camera) < 0.4)
        this.focusGoal = null;
    }
    this.controls.update();
    this.renderer.render(this.scene, this.camera);
  };
}
