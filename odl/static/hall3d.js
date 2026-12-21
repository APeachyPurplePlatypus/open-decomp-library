/* The Open Decompilation Library — Interactive 3D Enclave Vault-Archive Hall
   Powered by self-hosted vendored Three.js (MIT, zero CDN deps, strict CSP).
   Every shelf, bay, folio, claim spine, roadmap volume, symbol cabinet, and CRT desk
   reflects live ODL database state fetched from /hall.json. */
import * as THREE from "/static/vendor/three.module.min.js";

const host = document.getElementById("odl-hall-canvas");
if (host) {
  initHall().catch((err) => {
    const status = document.getElementById("odl-hall-status");
    const msg = document.getElementById("odl-hall-status-msg");
    if (status) status.setAttribute("data-hidden", "false");
    if (msg) msg.textContent = "3D Archive unavailable (" + (err && err.message ? err.message : "WebGL") + "). Browse the 2D Shelves below.";
  });
}

function getTheme() {
  const t = document.documentElement.getAttribute("data-theme") || "enclave";
  if (t === "robco" || t === "light") return t;
  return "enclave";
}

const THEME_PALETTES = {
  enclave: {
    bg: 0x090c10,
    fog: 0x0a0e14,
    fogDensity: 0.036,
    hemiSky: 0x6c90b8,
    hemiGround: 0x26180c,
    hemiInt: 0.65,
    lampColor: 0xffb65c,
    lampInt: 14.0,
    fillColor: 0x4ab3f4,
    fillInt: 2.6,
    trimColor: 0xeea638,
    crtGlow: 0xf0a83a,
    crtInk: "#ffd180",
    crtBg: "#120d05",
    moteColor: 0xffcf82,
    plaqueBg: "#0d131b",
    plaqueBorder: "#c8903e",
    plaqueText: "#ffd180",
    woodTint: 0x7b4c26,
    steelTint: 0x28323e,
    floorTint: 0x1a1e24,
  },
  robco: {
    bg: 0x040b06,
    fog: 0x050e07,
    fogDensity: 0.042,
    hemiSky: 0x45b86c,
    hemiGround: 0x0b1c10,
    hemiInt: 0.62,
    lampColor: 0x62ff9a,
    lampInt: 12.5,
    fillColor: 0x3eff7f,
    fillInt: 3.4,
    trimColor: 0x3eff7f,
    crtGlow: 0x3eff7f,
    crtInk: "#8dffb3",
    crtBg: "#041208",
    moteColor: 0x7affaa,
    plaqueBg: "#07140b",
    plaqueBorder: "#35b864",
    plaqueText: "#8dffb3",
    woodTint: 0x435234,
    steelTint: 0x16291c,
    floorTint: 0x0d1911,
  },
  light: {
    bg: 0xefe9dc,
    fog: 0xeee8da,
    fogDensity: 0.022,
    hemiSky: 0xfff8eb,
    hemiGround: 0x9c7b56,
    hemiInt: 1.35,
    lampColor: 0xffdfa8,
    lampInt: 9.5,
    fillColor: 0xc2d8f8,
    fillInt: 2.2,
    trimColor: 0xb87624,
    crtGlow: 0x3874d6,
    crtInk: "#d8ebff",
    crtBg: "#0f1c30",
    moteColor: 0xd9a85c,
    plaqueBg: "#2b2319",
    plaqueBorder: "#cfa054",
    plaqueText: "#f8e2b5",
    woodTint: 0xa47444,
    steelTint: 0x62676e,
    floorTint: 0x9b866d,
  },
};

const SPINE_COLORS = [
  "#6e2226", // deep oxblood
  "#1f3b4d", // archival navy
  "#244734", // british racing green
  "#5c3a1e", // antique walnut
  "#4c2b4f", // dark plum buckram
  "#6b4e1e", // aged ochre
  "#2c3b3d", // slate teal
  "#4f2720", // russet leather
];

const PROJECT_COLORS = {
  f4decomp: "#1f4263",
  fnvdecomp: "#6e4718",
  f3decomp: "#244d38",
  oblivion: "#632227",
  spore: "#3b2c66",
};

function hashStr(s) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return Math.abs(h);
}

function makeWoodTexture() {
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 256;
  const g = c.getContext("2d");
  g.fillStyle = "#8a5a30";
  g.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 90; i++) {
    const y = (i / 90) * 256;
    g.fillStyle = i % 2 === 0 ? "rgba(28,14,4,0.12)" : "rgba(255,212,155,0.06)";
    g.fillRect(0, y, 256, 1 + (i % 3));
  }
  for (let i = 0; i < 40; i++) {
    g.strokeStyle = "rgba(22,10,2,0.14)";
    g.lineWidth = 1.2;
    g.beginPath();
    const y0 = (i * 19) % 256;
    g.moveTo(0, y0);
    g.bezierCurveTo(85, y0 + ((i % 5) - 2) * 3, 170, y0 - ((i % 4) - 2) * 3, 256, y0);
    g.stroke();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function makeFloorTexture() {
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 256;
  const g = c.getContext("2d");
  g.fillStyle = "#7a7d84";
  g.fillRect(0, 0, 256, 256);
  const rows = 8;
  const rh = 256 / rows;
  for (let r = 0; r < rows; r++) {
    const off = (r % 2) * 64;
    for (let x = -64; x < 256; x += 128) {
      const shade = 112 + ((r * 13 + x) % 18);
      g.fillStyle = `rgb(${shade},${shade - 2},${shade - 5})`;
      g.fillRect(x + off + 1, r * rh + 1, 126, rh - 2);
    }
  }
  g.strokeStyle = "rgba(0,0,0,0.34)";
  g.lineWidth = 1;
  for (let r = 0; r <= rows; r++) {
    g.beginPath();
    g.moveTo(0, r * rh);
    g.lineTo(256, r * rh);
    g.stroke();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(6, 18);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function makeSteelTexture() {
  const c = document.createElement("canvas");
  c.width = 128;
  c.height = 128;
  const g = c.getContext("2d");
  g.fillStyle = "#8a949e";
  g.fillRect(0, 0, 128, 128);
  for (let y = 0; y < 128; y += 2) {
    g.fillStyle = y % 4 === 0 ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.08)";
    g.fillRect(0, y, 128, 1);
  }
  // Subtle Enclave rivet dots
  g.fillStyle = "rgba(255,255,255,0.16)";
  for (const [rx, ry] of [[10, 10], [118, 10], [10, 118], [118, 118]]) {
    g.beginPath();
    g.arc(rx, ry, 2.2, 0, Math.PI * 2);
    g.fill();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function makePagesTexture() {
  const c = document.createElement("canvas");
  c.width = 64;
  c.height = 128;
  const g = c.getContext("2d");
  g.fillStyle = "#dcd3be";
  g.fillRect(0, 0, 64, 128);
  for (let x = 0; x < 64; x += 3) {
    g.fillStyle = x % 6 === 0 ? "rgba(90,72,45,0.16)" : "rgba(255,255,255,0.22)";
    g.fillRect(x, 0, 1, 128);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function makeSpineTexture(opts) {
  const c = document.createElement("canvas");
  c.width = 128;
  c.height = 512;
  const g = c.getContext("2d");

  // Leather/cloth base gradient
  const grad = g.createLinearGradient(0, 0, 128, 0);
  grad.addColorStop(0, "rgba(0,0,0,0.38)");
  grad.addColorStop(0.18, "rgba(255,255,255,0.07)");
  grad.addColorStop(0.5, "rgba(255,255,255,0.02)");
  grad.addColorStop(0.84, "rgba(0,0,0,0.08)");
  grad.addColorStop(1, "rgba(0,0,0,0.44)");
  g.fillStyle = opts.color;
  g.fillRect(0, 0, 128, 512);
  g.fillStyle = grad;
  g.fillRect(0, 0, 128, 512);

  // Subtle horizontal cloth/leather rib texture
  g.fillStyle = "rgba(0,0,0,0.07)";
  for (let y = 0; y < 512; y += 6) {
    g.fillRect(0, y, 128, 1);
  }

  // Embossed gold/brass binding bands
  const gold = opts.gold || "#d9a959";
  g.fillStyle = gold;
  for (const by of [28, 42, 412, 488]) {
    g.fillRect(10, by, 108, 4);
  }

  // Verified emerald/gold medallion near top
  if (opts.verified) {
    g.fillStyle = "#3ed57a";
    g.beginPath();
    g.arc(64, 70, 11, 0, Math.PI * 2);
    g.fill();
    g.strokeStyle = "#f5e3b3";
    g.lineWidth = 2.5;
    g.stroke();
  } else if (opts.badgeColor) {
    g.fillStyle = opts.badgeColor;
    g.fillRect(28, 60, 72, 12);
  }

  // Vertical spine title
  g.save();
  g.translate(64, 240);
  g.rotate(-Math.PI / 2);
  g.fillStyle = "#f6ebd4";
  g.font = "600 22px 'Katagami Sans', system-ui, sans-serif";
  g.textAlign = "center";
  g.textBaseline = "middle";
  const label = (opts.spineTitle || "").slice(0, 26);
  g.fillText(label, 0, 0, 295);
  g.restore();

  // Call number plate at foot of spine
  g.fillStyle = "rgba(10,12,16,0.72)";
  g.fillRect(14, 428, 100, 48);
  g.strokeStyle = gold;
  g.lineWidth = 2;
  g.strokeRect(14, 428, 100, 48);
  g.fillStyle = "#ffe2a8";
  g.font = "700 22px 'Ioskeley Mono', Consolas, monospace";
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.fillText((opts.code || "").slice(0, 8), 64, 453, 92);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

function makePlaqueCanvas(code, title, pal) {
  const c = document.createElement("canvas");
  c.width = 512;
  c.height = 96;
  drawPlaque(c, code, title, pal);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return { canvas: c, tex, code, title };
}

function drawPlaque(c, code, title, pal) {
  const g = c.getContext("2d");
  g.fillStyle = pal.plaqueBg;
  g.fillRect(0, 0, 512, 96);
  g.strokeStyle = pal.plaqueBorder;
  g.lineWidth = 5;
  g.strokeRect(5, 5, 502, 86);
  g.strokeStyle = "rgba(255,255,255,0.12)";
  g.lineWidth = 1.5;
  g.strokeRect(12, 12, 488, 72);
  g.fillStyle = pal.plaqueText;
  g.font = "700 20px 'Ioskeley Mono', Consolas, monospace";
  g.textAlign = "left";
  g.textBaseline = "middle";
  g.fillText(code, 26, 33);
  g.fillStyle = "#f4efe2";
  g.font = "600 28px 'Katagami Sans', system-ui, sans-serif";
  g.fillText(title, 26, 65, 460);
}

function makeMoteTexture() {
  const c = document.createElement("canvas");
  c.width = 32;
  c.height = 32;
  const g = c.getContext("2d");
  const r = g.createRadialGradient(16, 16, 1, 16, 16, 15);
  r.addColorStop(0, "rgba(255,255,255,0.95)");
  r.addColorStop(0.45, "rgba(255,240,200,0.45)");
  r.addColorStop(1, "rgba(255,240,200,0)");
  g.fillStyle = r;
  g.fillRect(0, 0, 32, 32);
  return new THREE.CanvasTexture(c);
}

function drawCrtScreen(canvas, stats, pal, blinkOn) {
  const g = canvas.getContext("2d");
  g.fillStyle = pal.crtBg;
  g.fillRect(0, 0, 512, 320);

  // Subtle scanlines on CRT
  g.fillStyle = "rgba(0,0,0,0.24)";
  for (let y = 0; y < 320; y += 4) {
    g.fillRect(0, y, 512, 2);
  }

  g.strokeStyle = pal.crtInk;
  g.lineWidth = 3;
  g.strokeRect(14, 14, 484, 292);

  g.fillStyle = pal.crtInk;
  g.font = "700 21px 'Ioskeley Mono', Consolas, monospace";
  g.fillText("ENCLAVE ARCHIVE OS // ODL v1.10", 30, 52);
  g.fillRect(30, 64, 452, 2);

  g.font = "500 19px 'Ioskeley Mono', Consolas, monospace";
  const lines = [
    `> VOLUMES CATALOGED : ${String(stats.claims || 0).padStart(4, "0")}`,
    `> COMPILER VERIFIED : ${String(stats.verified || 0).padStart(4, "0")}`,
    `> ACTIVE ROADMAPS   : ${String(stats.roadmaps || 0).padStart(4, "0")}`,
    `> SYMBOL INDEX      : ${(stats.facts_functions || 0).toLocaleString("en-GB")} SYMS`,
    `> ZERO-LEAK STATUS  : CLEAN ROOM OK`,
    "",
    `> CLICK TERMINAL TO SEARCH${blinkOn ? "_" : " "}`,
  ];
  lines.forEach((ln, i) => {
    g.fillText(ln, 30, 102 + i * 29);
  });
}

async function initHall() {
  const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const resp = await fetch("/hall.json", { credentials: "same-origin" });
  if (!resp.ok) throw new Error("hall.json HTTP " + resp.status);
  const data = await resp.json();

  const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(host.clientWidth || 960, host.clientHeight || 560);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.12;
  host.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(48, (host.clientWidth || 960) / (host.clientHeight || 560), 0.1, 80);

  let curTheme = getTheme();
  let pal = THEME_PALETTES[curTheme];
  scene.background = new THREE.Color(pal.bg);
  scene.fog = new THREE.FogExp2(pal.fog, pal.fogDensity);

  // Shared materials (dynamically re-tinted on theme switch)
  const woodTex = makeWoodTexture();
  const steelTex = makeSteelTexture();
  const floorTex = makeFloorTexture();
  const pagesTex = makePagesTexture();

  const woodMat = new THREE.MeshStandardMaterial({ map: woodTex, color: pal.woodTint, roughness: 0.62, metalness: 0.08 });
  const shelfBackMat = new THREE.MeshStandardMaterial({ map: woodTex, color: 0x301b0d, roughness: 0.85, metalness: 0.04 });
  const steelMat = new THREE.MeshStandardMaterial({ map: steelTex, color: pal.steelTint, roughness: 0.42, metalness: 0.68 });
  const brassMat = new THREE.MeshStandardMaterial({ color: 0xcfa04c, roughness: 0.28, metalness: 0.82 });
  const trimGlowMat = new THREE.MeshStandardMaterial({
    color: pal.trimColor, emissive: pal.trimColor, emissiveIntensity: 0.9, roughness: 0.3, metalness: 0.4,
  });
  const floorMat = new THREE.MeshStandardMaterial({ map: floorTex, color: pal.floorTint, roughness: 0.34, metalness: 0.24 });
  const pagesMat = new THREE.MeshStandardMaterial({ map: pagesTex, roughness: 0.85, metalness: 0.02 });
  const fillerMats = ["#3a1a1c", "#182834", "#1b3024", "#3b2615", "#2a2333"].map(
    (col) => new THREE.MeshStandardMaterial({ color: col, roughness: 0.78, metalness: 0.06 })
  );

  // Lighting rig
  const hemi = new THREE.HemisphereLight(pal.hemiSky, pal.hemiGround, pal.hemiInt);
  scene.add(hemi);

  const dirLight = new THREE.DirectionalLight(0xfff0d6, 0.55);
  dirLight.position.set(1.5, 9, 8);
  scene.add(dirLight);

  const aisleLights = [];
  const lampFixtures = [];
  for (const lz of [4.2, -2.2, -8.6, -13.2]) {
    const pt = new THREE.PointLight(pal.lampColor, pal.lampInt, 14, 1.7);
    pt.position.set(0, 4.9, lz);
    scene.add(pt);
    aisleLights.push(pt);

    // Overhead recessed vault light bar
    const bar = new THREE.Mesh(new THREE.BoxGeometry(2.8, 0.09, 0.34), trimGlowMat);
    bar.position.set(0, 5.95, lz);
    scene.add(bar);
    lampFixtures.push(bar);
  }

  const fillLeft = new THREE.PointLight(pal.fillColor, pal.fillInt, 16, 1.8);
  fillLeft.position.set(-1.8, 2.2, -5.2);
  scene.add(fillLeft);
  const fillRight = new THREE.PointLight(pal.fillColor, pal.fillInt, 16, 1.8);
  fillRight.position.set(1.8, 2.2, -5.2);
  scene.add(fillRight);

  // Architecture: Floor, ceiling, side walls, rear wall, Enclave vault steel ribs, brass aisle rails
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(14, 34), floorMat);
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(0, 0, -3.5);
  scene.add(floor);

  const ceiling = new THREE.Mesh(new THREE.PlaneGeometry(14, 34), steelMat);
  ceiling.rotation.x = Math.PI / 2;
  ceiling.position.set(0, 6.1, -3.5);
  scene.add(ceiling);

  for (const sx of [-4.55, 4.55]) {
    const wall = new THREE.Mesh(new THREE.BoxGeometry(0.3, 6.2, 34), steelMat);
    wall.position.set(sx, 3.1, -3.5);
    scene.add(wall);
  }
  const backWall = new THREE.Mesh(new THREE.BoxGeometry(10, 6.2, 0.35), steelMat);
  backWall.position.set(0, 3.1, -15.4);
  scene.add(backWall);

  // Brass aisle guide strips on the floor
  for (const gx of [-1.55, 1.55]) {
    const rail = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.015, 25), trimGlowMat);
    rail.position.set(gx, 0.008, -2.5);
    scene.add(rail);
  }

  // Enclave Vault steel arch ribs down the corridor
  for (const rz of [7.5, 1.0, -5.4, -11.8, -15.0]) {
    const ribG = new THREE.Group();
    const leftP = new THREE.Mesh(new THREE.BoxGeometry(0.38, 6.1, 0.42), steelMat);
    leftP.position.set(-4.25, 3.05, 0);
    const rightP = new THREE.Mesh(new THREE.BoxGeometry(0.38, 6.1, 0.42), steelMat);
    rightP.position.set(4.25, 3.05, 0);
    const beam = new THREE.Mesh(new THREE.BoxGeometry(8.9, 0.34, 0.44), steelMat);
    beam.position.set(0, 5.95, 0);
    const trim = new THREE.Mesh(new THREE.BoxGeometry(8.2, 0.05, 0.46), brassMat);
    trim.position.set(0, 5.76, 0);
    ribG.add(leftP, rightP, beam, trim);
    ribG.position.z = rz;
    scene.add(ribG);
  }

  // Interactive registry
  const interactiveMeshes = [];
  const bookRecords = [];
  const plaqueList = [];

  // Bookcase builder: floor-to-ceiling oak/mahogany bay with 4 shelves, brass rail, reading lamp, plaque
  function buildBookcaseBay(cfg) {
    const group = new THREE.Group();
    const W = cfg.width || 5.2;
    const H = 5.1;
    const D = 0.74;

    // Back panel, sides, crown cornice, waist reading ledge
    const back = new THREE.Mesh(new THREE.BoxGeometry(W, H, 0.08), shelfBackMat);
    back.position.set(0, H / 2, -D / 2 + 0.04);
    group.add(back);

    for (const sx of [-W / 2 + 0.08, W / 2 - 0.08]) {
      const side = new THREE.Mesh(new THREE.BoxGeometry(0.16, H, D), woodMat);
      side.position.set(sx, H / 2, 0);
      group.add(side);
    }
    const basePlinth = new THREE.Mesh(new THREE.BoxGeometry(W + 0.14, 0.56, D + 0.18), woodMat);
    basePlinth.position.set(0, 0.28, 0.07);
    group.add(basePlinth);

    const crown = new THREE.Mesh(new THREE.BoxGeometry(W + 0.22, 0.26, D + 0.2), woodMat);
    crown.position.set(0, H + 0.08, 0.08);
    group.add(crown);

    const brassCrown = new THREE.Mesh(new THREE.BoxGeometry(W + 0.12, 0.04, 0.05), brassMat);
    brassCrown.position.set(0, H - 0.06, D / 2 + 0.12);
    group.add(brassCrown);

    // Overhead Bay Plaque
    const pq = makePlaqueCanvas(cfg.bayCode, cfg.bayTitle, pal);
    plaqueList.push(pq);
    const pqMat = new THREE.MeshStandardMaterial({ map: pq.tex, roughness: 0.45, metalness: 0.25 });
    const plaque = new THREE.Mesh(new THREE.BoxGeometry(2.65, 0.5, 0.07), pqMat);
    plaque.position.set(0, H + 0.52, D / 2 + 0.06);
    group.add(plaque);

    // 4 interior shelves
    const tierYs = [0.62, 1.66, 2.70, 3.74];
    for (const ty of tierYs) {
      const plank = new THREE.Mesh(new THREE.BoxGeometry(W - 0.16, 0.07, D + 0.04), woodMat);
      plank.position.set(0, ty, 0.02);
      group.add(plank);
      const lip = new THREE.Mesh(new THREE.BoxGeometry(W - 0.2, 0.025, 0.03), brassMat);
      lip.position.set(0, ty + 0.03, D / 2 + 0.03);
      group.add(lip);
    }

    // Banker's brass + emerald reading lamp perched on left plinth edge
    const lampBase = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.14, 0.05, 16), brassMat);
    lampBase.position.set(-W / 2 + 0.34, 0.59, D / 2 + 0.08);
    const lampStem = new THREE.Mesh(new THREE.CylinderGeometry(0.022, 0.026, 0.32, 10), brassMat);
    lampStem.position.set(-W / 2 + 0.34, 0.76, D / 2 + 0.08);
    const shadeMat = new THREE.MeshStandardMaterial({
      color: 0x1e8f52, emissive: 0x1a7a44, emissiveIntensity: 0.65, roughness: 0.22, metalness: 0.15,
    });
    const lampShade = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.11, 0.16), shadeMat);
    lampShade.position.set(-W / 2 + 0.34, 0.93, D / 2 + 0.12);
    lampShade.rotation.x = 0.22;
    group.add(lampBase, lampStem, lampShade);

    // Populate interactive books across shelves (middle tiers first for comfortable eye-level reading)
    const tierOrder = [1, 2, 0, 3];
    const items = cfg.items || [];
    const usableW = W - 0.52;
    let itemIdx = 0;

    for (let ti = 0; ti < tierOrder.length; ti++) {
      const ty = tierYs[tierOrder[ti]] + 0.036;
      let cursorX = -usableW / 2;

      while (itemIdx < items.length && cursorX < usableW / 2 - 0.24) {
        const it = items[itemIdx];
        const hSeed = hashStr(it.code + it.title);
        const bw = it.width || Math.min(0.24, Math.max(0.115, 0.125 + ((hSeed % 5) * 0.016)));
        const bh = it.height || (0.68 + ((hSeed >> 3) % 7) * 0.028);
        const bd = it.depth || (0.48 + ((hSeed >> 6) % 4) * 0.025);

        if (cursorX + bw > usableW / 2) break;

        const spineColor = it.color || SPINE_COLORS[hSeed % SPINE_COLORS.length];
        const spineTex = makeSpineTexture({
          color: spineColor,
          spineTitle: it.spineTitle || it.title,
          code: it.code,
          verified: !!it.verified,
          badgeColor: it.badgeColor,
        });
        const coverMat = new THREE.MeshStandardMaterial({
          color: spineColor, roughness: 0.68, metalness: 0.08,
        });
        const spineMat = new THREE.MeshStandardMaterial({
          map: spineTex, roughness: 0.54, metalness: 0.12,
        });
        // BoxGeometry face order: +x, -x, +y (top pages), -y (bottom), +z (spine facing aisle), -z (fore-edge pages)
        const mats = [coverMat, coverMat, pagesMat, coverMat, spineMat, pagesMat];
        const mesh = new THREE.Mesh(new THREE.BoxGeometry(bw, bh, bd), mats);
        const baseZ = D / 2 - bd / 2 - 0.04;
        mesh.position.set(cursorX + bw / 2, ty + bh / 2, baseZ);
        group.add(mesh);

        const rec = {
          mesh,
          spineMat,
          data: it,
          bayId: cfg.bayId,
          baseX: cursorX + bw / 2,
          baseY: ty + bh / 2,
          baseZ,
          pull: 0,
          targetPull: 0,
        };
        mesh.userData = { kind: "book", record: rec };
        interactiveMeshes.push(mesh);
        bookRecords.push(rec);

        cursorX += bw + 0.018;
        itemIdx++;
      }

      // Fill remaining shelf space with authentic muted archival leather volumes so stacks look full
      let fIdx = 0;
      while (cursorX < usableW / 2 - 0.14) {
        const fw = Math.min(usableW / 2 - cursorX, 0.095 + ((fIdx * 17 + ti * 7) % 5) * 0.018);
        if (fw < 0.075) break;
        const fh = 0.62 + ((fIdx * 13 + ti * 11) % 6) * 0.032;
        const fd = 0.44;
        const fmesh = new THREE.Mesh(
          new THREE.BoxGeometry(fw, fh, fd),
          fillerMats[(fIdx + ti) % fillerMats.length]
        );
        fmesh.position.set(cursorX + fw / 2, ty + fh / 2, D / 2 - fd / 2 - 0.1);
        group.add(fmesh);
        cursorX += fw + 0.014;
        fIdx++;
      }
    }

    group.position.set(cfg.x, 0, cfg.z);
    group.rotation.y = cfg.rotY || 0;
    scene.add(group);
    return group;
  }

  // Prepare live items from /hall.json for all 6 side bays + Rear Apse
  const projectItems = (data.projects || []).map((p) => ({
    kind: "project",
    code: p.id.slice(0, 6).toUpperCase(),
    eyebrow: "PROJECT SHELF // " + (p.default_isa || ""),
    title: p.title,
    spineTitle: p.title.split("(")[0].replace("Shelf", "").trim(),
    subtitle: p.subtitle,
    fix: `${p.inherited_claims} inherited claims · ${p.oracles.join(", ")}`,
    body: p.subtitle || "",
    pills: [p.default_isa, p.public_read ? "OPEN SHELF" : "PRIVATE", `${p.inherited_claims} claims`],
    href: p.href,
    color: PROJECT_COLORS[p.id] || "#293d5c",
    width: 0.34,
    height: 0.84,
    depth: 0.56,
    verified: p.public_read,
  }));

  const toolchainItems = (data.toolchains || []).map((s) => ({
    kind: "section",
    code: (s.slug.split("/")[1] || s.slug).slice(0, 7).toUpperCase(),
    eyebrow: "COMPILER MANUAL // " + s.slug,
    title: s.title,
    spineTitle: s.slug,
    fix: `${s.claim_count} cataloged claims · ISA pack ${s.isa_pack}`,
    body: `Layer 1 clean-room compiler reference section (${s.arch || ""} ${s.compiler || ""} ${s.version || ""}).`,
    pills: [s.slug, s.isa_pack, `${s.claim_count} claims`],
    href: s.href,
    color: s.arch === "x64" ? "#1e3d5f" : s.arch === "x86" ? "#6b391a" : s.arch === "ppc" ? "#3f2e63" : "#1c4d3e",
    width: Math.min(0.32, 0.16 + Math.min(s.claim_count, 20) * 0.008),
    height: 0.80,
    verified: s.claim_count > 0,
  }));

  const mwItems = (data.middleware || []).map((s, idx) => ({
    kind: "section",
    code: (s.slug.split("/")[1] || s.slug).slice(0, 7).toUpperCase(),
    eyebrow: "MIDDLEWARE VOLUME // " + s.slug,
    title: s.title,
    spineTitle: s.title,
    fix: `${s.claim_count} cross-project claims shared across decomp projects.`,
    body: `Reusable middleware idioms & ABI quirks for ${s.title}.`,
    pills: [s.slug, "middleware", `${s.claim_count} claims`],
    href: s.href,
    color: SPINE_COLORS[(idx + 2) % SPINE_COLORS.length],
    width: 0.28,
    height: 0.82,
    verified: s.claim_count > 0,
  }));

  const allClaims = (data.claims || []).map((c) => ({
    kind: "claim",
    code: c.id,
    eyebrow: `${c.id} // ${c.isa_pack} // ${c.status.toUpperCase()}`,
    title: c.title,
    spineTitle: c.title,
    fix: c.fix || "",
    body: c.body || "",
    codePreview: c.probe_snippet || "",
    pills: [
      c.status,
      c.verified ? ("verified · " + (c.kit_version || "compiler")) : c.kind,
      ...(c.sections || []).slice(0, 2),
      ...(c.symptoms || []).slice(0, 2),
    ],
    href: c.href,
    verified: !!c.verified,
    isa_pack: c.isa_pack,
  }));

  const x64Claims = allClaims.filter((c) => c.isa_pack === "x64-msvc");
  const x86Claims = allClaims.filter((c) => c.isa_pack === "x86-msvc");
  const otherClaims = allClaims.filter((c) => c.isa_pack !== "x64-msvc" && c.isa_pack !== "x86-msvc");

  const apseItems = (data.roadmaps || []).map((rm) => ({
    kind: "roadmap",
    code: rm.id,
    eyebrow: `SUBSYSTEM ROADMAP // ${rm.id} // ${rm.status.toUpperCase()}`,
    title: rm.title,
    spineTitle: rm.title,
    fix: `${rm.matched_targets}/${rm.total_targets} targets matched (${rm.progress_pct}%)`,
    body: rm.spec_md || "",
    codePreview: rm.suggested_header || "",
    pills: [rm.id, rm.status, `${rm.total_targets} targets`, rm.section_slug || "multi"].filter(Boolean),
    href: rm.href,
    color: "#6b2622",
    width: 0.36,
    height: 0.86,
    depth: 0.56,
    badgeColor: "#eea638",
  }));

  if (data.facts && data.facts.loaded) {
    apseItems.push({
      kind: "facts",
      code: "INDEX",
      eyebrow: "READ-ONLY SYMBOL INDEX // FACTS.SQLITE3",
      title: `Symbol & Module Explorer (${(data.facts.functions || 0).toLocaleString("en-GB")} symbols)`,
      spineTitle: "SPORE SYMBOL INDEX",
      fix: `${(data.facts.functions || 0).toLocaleString("en-GB")} functions · ${data.facts.units} modules · ${(data.facts.globals || 0).toLocaleString("en-GB")} globals`,
      body: `Read-only multi-compiler symbol map (${data.facts.source || "facts.sqlite3"}). Search by exact hex address, module name, or FTS symbol query.`,
      pills: ["read-only", `${data.facts.units} modules`, "VC2003 / VS2008"],
      href: "/facts",
      color: "#1b4a42",
      width: 0.42,
      height: 0.88,
      depth: 0.58,
      verified: true,
    });
  }

  // Place all 7 bays
  buildBookcaseBay({ bayId: "projects", bayCode: "BAY 01", bayTitle: "PROJECT SHELVES", x: -3.98, z: 4.2, rotY: Math.PI / 2, items: projectItems });
  buildBookcaseBay({ bayId: "compilers", bayCode: "BAY 02", bayTitle: "COMPILERS & ABI", x: 3.98, z: 4.2, rotY: -Math.PI / 2, items: toolchainItems });
  buildBookcaseBay({ bayId: "middleware", bayCode: "BAY 03", bayTitle: "MIDDLEWARE VOLUMES", x: -3.98, z: -2.2, rotY: Math.PI / 2, items: mwItems });
  buildBookcaseBay({ bayId: "x64", bayCode: "BAY 04", bayTitle: "x64 MSVC STACKS", x: 3.98, z: -2.2, rotY: -Math.PI / 2, items: x64Claims });
  buildBookcaseBay({ bayId: "x86", bayCode: "BAY 05", bayTitle: "x86 MSVC STACKS", x: -3.98, z: -8.6, rotY: Math.PI / 2, items: x86Claims });
  buildBookcaseBay({ bayId: "console", bayCode: "BAY 06", bayTitle: "PPC · MIPS & LEGACY", x: 3.98, z: -8.6, rotY: -Math.PI / 2, items: otherClaims });
  buildBookcaseBay({ bayId: "roadmaps", bayCode: "APSE 07", bayTitle: "ROADMAPS & INDEX", x: 0, z: -14.75, rotY: 0, width: 6.4, items: apseItems });

  // Central Enclave Archive CRT Terminal Desk (x = 0, z = -5.4)
  const deskGroup = new THREE.Group();
  const deskTop = new THREE.Mesh(new THREE.BoxGeometry(2.05, 0.1, 1.1), woodMat);
  deskTop.position.set(0, 0.84, 0);
  const deskPedL = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.82, 0.92), steelMat);
  deskPedL.position.set(-0.84, 0.41, 0);
  const deskPedR = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.82, 0.92), steelMat);
  deskPedR.position.set(0.84, 0.41, 0);
  const deskModesty = new THREE.Mesh(new THREE.BoxGeometry(1.55, 0.56, 0.08), steelMat);
  deskModesty.position.set(0, 0.48, -0.35);
  deskGroup.add(deskTop, deskPedL, deskPedR, deskModesty);

  // Retro-futuristic Fallout/Enclave CRT Terminal housing
  const crtBody = new THREE.Mesh(new THREE.BoxGeometry(0.92, 0.66, 0.62), steelMat);
  crtBody.position.set(0, 1.24, -0.05);
  const crtBezel = new THREE.Mesh(new THREE.BoxGeometry(0.84, 0.54, 0.06), brassMat);
  crtBezel.position.set(0, 1.25, 0.26);
  const crtKb = new THREE.Mesh(new THREE.BoxGeometry(0.76, 0.06, 0.24), steelMat);
  crtKb.position.set(0, 0.92, 0.34);
  crtKb.rotation.x = 0.12;

  const crtCanvas = document.createElement("canvas");
  crtCanvas.width = 512;
  crtCanvas.height = 320;
  drawCrtScreen(crtCanvas, data.stats || {}, pal, true);
  const crtTex = new THREE.CanvasTexture(crtCanvas);
  crtTex.colorSpace = THREE.SRGBColorSpace;
  const crtScreenMat = new THREE.MeshStandardMaterial({
    map: crtTex, emissiveMap: crtTex, emissive: 0xffffff, emissiveIntensity: 0.72, roughness: 0.22, metalness: 0.1,
  });
  const crtScreen = new THREE.Mesh(new THREE.PlaneGeometry(0.76, 0.46), crtScreenMat);
  crtScreen.position.set(0, 1.25, 0.295);
  crtScreen.userData = {
    kind: "terminal",
    title: "Enclave Archive Search Terminal",
    code: "TERM-01",
    fix: "Open Ctrl+K fuzzy Quick-Jump palette or jump to Zero-Leak Diff Search.",
  };
  interactiveMeshes.push(crtScreen);

  const crtLight = new THREE.PointLight(pal.crtGlow, 3.8, 6.5, 2.0);
  crtLight.position.set(0, 1.35, 0.75);
  deskGroup.add(crtBody, crtBezel, crtKb, crtScreen, crtLight);
  deskGroup.position.set(0, 0, -5.4);
  scene.add(deskGroup);

  // Floating golden dust motes
  const moteCount = reduced ? 0 : 180;
  let motePoints = null;
  let moteMat = null;
  if (moteCount > 0) {
    const moteGeo = new THREE.BufferGeometry();
    const pos = new Float32Array(moteCount * 3);
    for (let i = 0; i < moteCount; i++) {
      pos[i * 3] = (Math.random() - 0.5) * 7.2;
      pos[i * 3 + 1] = 0.5 + Math.random() * 5.0;
      pos[i * 3 + 2] = 7.0 - Math.random() * 21.0;
    }
    moteGeo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    moteMat = new THREE.PointsMaterial({
      color: pal.moteColor,
      map: makeMoteTexture(),
      size: 0.11,
      transparent: true,
      opacity: 0.52,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    motePoints = new THREE.Points(moteGeo, moteMat);
    scene.add(motePoints);
  }

  // Camera waypoints for the Bottom Bay Teleport Dock
  const WAYPOINTS = {
    overview:   { pos: new THREE.Vector3(0, 2.25, 9.6),  yaw: 0,     pitch: -0.04 },
    projects:   { pos: new THREE.Vector3(-0.35, 2.15, 4.3), yaw: 1.38,  pitch: -0.02 },
    compilers:  { pos: new THREE.Vector3(0.35, 2.15, 4.3),  yaw: -1.38, pitch: -0.02 },
    middleware: { pos: new THREE.Vector3(-0.35, 2.15, -2.1), yaw: 1.38, pitch: -0.02 },
    x64:        { pos: new THREE.Vector3(0.35, 2.15, -2.1),  yaw: -1.38, pitch: -0.02 },
    x86:        { pos: new THREE.Vector3(-0.35, 2.15, -8.5), yaw: 1.38, pitch: -0.02 },
    console:    { pos: new THREE.Vector3(0.35, 2.15, -8.5),  yaw: -1.38, pitch: -0.02 },
    roadmaps:   { pos: new THREE.Vector3(0, 2.2, -10.1),  yaw: 0,     pitch: -0.02 },
    terminal:   { pos: new THREE.Vector3(0, 1.75, -3.1),  yaw: 0,     pitch: -0.18 },
  };

  const camPos = WAYPOINTS.overview.pos.clone();
  const targetPos = WAYPOINTS.overview.pos.clone();
  let curYaw = 0;
  let targetYaw = 0;
  let curPitch = -0.04;
  let targetPitch = -0.04;
  camera.position.copy(camPos);

  function setBayActive(id) {
    document.querySelectorAll("[data-hall-bay]").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-hall-bay") === id));
    });
  }

  function flyToBay(id) {
    const wp = WAYPOINTS[id] || WAYPOINTS.overview;
    targetPos.copy(wp.pos);
    targetYaw = wp.yaw;
    targetPitch = wp.pitch;
    setBayActive(id);
  }

  document.querySelectorAll("[data-hall-bay]").forEach((btn) => {
    btn.addEventListener("click", () => {
      closeDrawer();
      flyToBay(btn.getAttribute("data-hall-bay"));
    });
  });
  const resetBtn = document.getElementById("odl-hall-reset");
  if (resetBtn) {
    resetBtn.addEventListener("click", () => {
      closeDrawer();
      flyToBay("overview");
    });
  }

  // Hover Reticle & Slide-Out Reader Drawer DOM refs (strictly textContent/createElement)
  const reticle = document.getElementById("odl-hall-reticle");
  const hrCode = document.getElementById("odl-hr-code");
  const hrBadge = document.getElementById("odl-hr-badge");
  const hrTitle = document.getElementById("odl-hr-title");
  const hrFix = document.getElementById("odl-hr-fix");

  const drawer = document.getElementById("odl-hall-drawer");
  const drEyebrow = document.getElementById("odl-dr-eyebrow");
  const drTitle = document.getElementById("odl-dr-title");
  const drBody = document.getElementById("odl-dr-body");
  const drOpenLink = document.getElementById("odl-dr-open");
  const drCloseBtn = document.getElementById("odl-dr-close");

  let hoveredRec = null;
  let activeRec = null;

  function openBookDrawer(rec) {
    if (activeRec && activeRec !== rec) activeRec.targetPull = 0;
    activeRec = rec;
    rec.targetPull = 1.0;

    const it = rec.data;
    if (drEyebrow) drEyebrow.textContent = it.eyebrow || it.code;
    if (drTitle) drTitle.textContent = it.title || it.code;
    if (drOpenLink) drOpenLink.setAttribute("href", it.href || "/catalog");

    if (drBody) {
      drBody.textContent = "";
      if (it.pills && it.pills.length) {
        const pr = document.createElement("div");
        pr.className = "hall-drawer-pills";
        it.pills.forEach((pTxt) => {
          const sp = document.createElement("span");
          sp.className = "pill" + (String(pTxt).startsWith("verified") ? " ok" : "");
          sp.textContent = pTxt;
          pr.appendChild(sp);
        });
        drBody.appendChild(pr);
      }
      if (it.fix) {
        const pFix = document.createElement("p");
        const st = document.createElement("strong");
        st.textContent = "Summary / Fix: ";
        pFix.appendChild(st);
        pFix.appendChild(document.createTextNode(it.fix));
        drBody.appendChild(pFix);
      }
      if (it.body) {
        const pBody = document.createElement("p");
        pBody.textContent = it.body;
        drBody.appendChild(pBody);
      }
      if (it.codePreview) {
        const pre = document.createElement("pre");
        pre.textContent = it.codePreview;
        drBody.appendChild(pre);
      }
    }
    if (drawer) drawer.setAttribute("data-open", "true");
  }

  function closeDrawer() {
    if (activeRec) {
      activeRec.targetPull = 0;
      activeRec = null;
    }
    if (drawer) drawer.setAttribute("data-open", "false");
  }

  if (drCloseBtn) drCloseBtn.addEventListener("click", closeDrawer);

  function showReticle(meta) {
    if (!reticle) return;
    if (!meta) {
      reticle.setAttribute("data-visible", "false");
      return;
    }
    if (hrCode) hrCode.textContent = meta.code || "";
    if (hrBadge) hrBadge.textContent = meta.verified ? "VERIFIED" : (meta.kind || "").toUpperCase();
    if (hrTitle) hrTitle.textContent = meta.title || "";
    if (hrFix) hrFix.textContent = meta.fix || "";
    reticle.setAttribute("data-visible", "true");
  }

  // Pointer, Drag, Wheel-Glide, Raycasting, and WASD
  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2(-99, -99);
  let isDown = false;
  let dragDist = 0;
  let prevX = 0;
  let prevY = 0;
  const keys = new Set();

  function updatePointer(ev) {
    const rect = renderer.domElement.getBoundingClientRect();
    pointer.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
  }

  host.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    isDown = true;
    dragDist = 0;
    prevX = ev.clientX;
    prevY = ev.clientY;
    host.classList.add("dragging");
    updatePointer(ev);
  });

  window.addEventListener("pointermove", (ev) => {
    if (isDown) {
      const dx = ev.clientX - prevX;
      const dy = ev.clientY - prevY;
      dragDist += Math.hypot(dx, dy);
      prevX = ev.clientX;
      prevY = ev.clientY;
      targetYaw -= dx * 0.0045;
      targetPitch = Math.max(-0.52, Math.min(0.46, targetPitch - dy * 0.0035));
      setBayActive("");
    }
    const rect = renderer.domElement.getBoundingClientRect();
    if (ev.clientX >= rect.left && ev.clientX <= rect.right && ev.clientY >= rect.top && ev.clientY <= rect.bottom) {
      updatePointer(ev);
    } else {
      pointer.set(-99, -99);
    }
  });

  window.addEventListener("pointerup", (ev) => {
    if (!isDown) return;
    isDown = false;
    host.classList.remove("dragging");
    if (dragDist < 7) {
      updatePointer(ev);
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(interactiveMeshes, false);
      if (hits.length) {
        const ud = hits[0].object.userData;
        if (ud && ud.kind === "book") {
          openBookDrawer(ud.record);
        } else if (ud && ud.kind === "terminal") {
          flyToBay("terminal");
          window.dispatchEvent(new CustomEvent("odl-open-palette"));
        }
      }
    }
  });

  host.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const step = ev.deltaY * 0.0065;
    const fwdX = -Math.sin(targetYaw);
    const fwdZ = -Math.cos(targetYaw);
    targetPos.x = Math.max(-2.15, Math.min(2.15, targetPos.x + fwdX * step));
    targetPos.z = Math.max(-11.4, Math.min(10.4, targetPos.z + fwdZ * step));
    setBayActive("");
  }, { passive: false });

  window.addEventListener("keydown", (ev) => {
    const tag = (document.activeElement && document.activeElement.tagName) || "";
    if (/INPUT|TEXTAREA|SELECT/.test(tag)) return;
    if (ev.key === "Escape") {
      closeDrawer();
      return;
    }
    if (["w", "a", "s", "d", "arrowup", "arrowdown", "arrowleft", "arrowright"].includes(ev.key.toLowerCase())) {
      keys.add(ev.key.toLowerCase());
    }
  });
  window.addEventListener("keyup", (ev) => keys.delete(ev.key.toLowerCase()));

  // Live theme re-lighting (Enclave <-> RobCo <-> Daylight)
  function applySceneTheme(t) {
    curTheme = (t === "robco" || t === "light") ? t : "enclave";
    pal = THEME_PALETTES[curTheme];
    scene.background.setHex(pal.bg);
    scene.fog.color.setHex(pal.fog);
    scene.fog.density = pal.fogDensity;
    hemi.color.setHex(pal.hemiSky);
    hemi.groundColor.setHex(pal.hemiGround);
    hemi.intensity = pal.hemiInt;
    aisleLights.forEach((l) => { l.color.setHex(pal.lampColor); l.intensity = pal.lampInt; });
    fillLeft.color.setHex(pal.fillColor);
    fillLeft.intensity = pal.fillInt;
    fillRight.color.setHex(pal.fillColor);
    fillRight.intensity = pal.fillInt;
    trimGlowMat.color.setHex(pal.trimColor);
    trimGlowMat.emissive.setHex(pal.trimColor);
    crtLight.color.setHex(pal.crtGlow);
    woodMat.color.setHex(pal.woodTint);
    steelMat.color.setHex(pal.steelTint);
    floorMat.color.setHex(pal.floorTint);
    if (moteMat) moteMat.color.setHex(pal.moteColor);
    plaqueList.forEach((pq) => {
      drawPlaque(pq.canvas, pq.code, pq.title, pal);
      pq.tex.needsUpdate = true;
    });
    drawCrtScreen(crtCanvas, data.stats || {}, pal, true);
    crtTex.needsUpdate = true;
  }

  window.addEventListener("odl-theme-change", (ev) => {
    if (ev && ev.detail && ev.detail.theme) applySceneTheme(ev.detail.theme);
  });

  // Resize handling
  function onResize() {
    const w = host.clientWidth || 960;
    const h = host.clientHeight || 560;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h);
  }
  if ("ResizeObserver" in window) {
    new ResizeObserver(onResize).observe(host);
  } else {
    window.addEventListener("resize", onResize);
  }

  // Hide loading overlay
  const statusEl = document.getElementById("odl-hall-status");
  if (statusEl) statusEl.setAttribute("data-hidden", "true");

  // Main render loop
  let lastT = performance.now();
  let blinkAcc = 0;
  let blinkOn = true;
  const lookTarget = new THREE.Vector3();

  function tick(now) {
    requestAnimationFrame(tick);
    const dt = Math.min(0.05, (now - lastT) / 1000);
    lastT = now;

    // Keyboard walkthrough glide
    if (keys.size) {
      const spd = 4.6 * dt;
      const fwdX = -Math.sin(targetYaw);
      const fwdZ = -Math.cos(targetYaw);
      const rgtX = Math.cos(targetYaw);
      const rgtZ = -Math.sin(targetYaw);
      if (keys.has("w") || keys.has("arrowup")) { targetPos.x += fwdX * spd; targetPos.z += fwdZ * spd; }
      if (keys.has("s") || keys.has("arrowdown")) { targetPos.x -= fwdX * spd; targetPos.z -= fwdZ * spd; }
      if (keys.has("d") || keys.has("arrowright")) { targetPos.x += rgtX * spd; targetPos.z += rgtZ * spd; }
      if (keys.has("a") || keys.has("arrowleft")) { targetPos.x -= rgtX * spd; targetPos.z -= rgtZ * spd; }
      targetPos.x = Math.max(-2.15, Math.min(2.15, targetPos.x));
      targetPos.z = Math.max(-11.4, Math.min(10.4, targetPos.z));
      setBayActive("");
    }

    // Smooth camera spring damping
    const damp = 1 - Math.exp(-7.5 * dt);
    camPos.lerp(targetPos, damp);
    curYaw += (targetYaw - curYaw) * damp;
    curPitch += (targetPitch - curPitch) * damp;

    const breatheY = reduced ? 0 : Math.sin(now * 0.0009) * 0.025;
    camera.position.set(camPos.x, camPos.y + breatheY, camPos.z);
    lookTarget.set(
      camPos.x - Math.sin(curYaw) * Math.cos(curPitch) * 4,
      camPos.y + breatheY + Math.sin(curPitch) * 4,
      camPos.z - Math.cos(curYaw) * Math.cos(curPitch) * 4
    );
    camera.lookAt(lookTarget);

    // Raycast hover detection
    if (!isDown && pointer.x > -2) {
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(interactiveMeshes, false);
      if (hits.length && hits[0].distance < 12.5) {
        const ud = hits[0].object.userData;
        host.classList.add("pointing");
        if (ud && ud.kind === "book") {
          if (hoveredRec && hoveredRec !== ud.record && hoveredRec !== activeRec) hoveredRec.targetPull = 0;
          hoveredRec = ud.record;
          if (hoveredRec !== activeRec) hoveredRec.targetPull = 0.58;
          showReticle(ud.record.data);
        } else if (ud && ud.kind === "terminal") {
          if (hoveredRec && hoveredRec !== activeRec) hoveredRec.targetPull = 0;
          hoveredRec = null;
          showReticle({ code: ud.code, kind: "terminal", title: ud.title, fix: ud.fix });
        }
      } else {
        host.classList.remove("pointing");
        if (hoveredRec && hoveredRec !== activeRec) hoveredRec.targetPull = 0;
        hoveredRec = null;
        showReticle(null);
      }
    }

    // Animate pulled/hovered books smoothly off their wooden shelves
    const pullDamp = 1 - Math.exp(-11 * dt);
    for (let i = 0; i < bookRecords.length; i++) {
      const r = bookRecords[i];
      if (Math.abs(r.pull - r.targetPull) > 0.001) {
        r.pull += (r.targetPull - r.pull) * pullDamp;
        r.mesh.position.z = r.baseZ + r.pull * 0.52;
        r.mesh.rotation.y = r.pull * 0.16;
        r.mesh.rotation.x = -r.pull * 0.05;
        r.spineMat.emissive.setHex(r.pull > 0.05 ? pal.trimColor : 0x000000);
        r.spineMat.emissiveIntensity = r.pull * 0.22;
      }
    }

    // Gentle floating golden dust motes
    if (motePoints && !reduced) {
      const arr = motePoints.geometry.attributes.position.array;
      for (let i = 0; i < moteCount; i++) {
        arr[i * 3 + 1] += 0.06 * dt;
        arr[i * 3] += Math.sin(now * 0.0004 + i) * 0.012 * dt;
        if (arr[i * 3 + 1] > 5.6) arr[i * 3 + 1] = 0.45;
      }
      motePoints.geometry.attributes.position.needsUpdate = true;
    }

    // Blink CRT terminal cursor every 650ms
    blinkAcc += dt;
    if (blinkAcc >= 0.65) {
      blinkAcc = 0;
      blinkOn = !blinkOn;
      drawCrtScreen(crtCanvas, data.stats || {}, pal, blinkOn);
      crtTex.needsUpdate = true;
    }

    renderer.render(scene, camera);
  }

  requestAnimationFrame(tick);
}
