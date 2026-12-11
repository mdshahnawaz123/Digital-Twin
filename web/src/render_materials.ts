/**
 * T-016: Pure PBR material mapping, visible scene extraction, triangle-cap guard,
 * section-plane triangle clipping, and tracked GPU resource disposal.
 *
 * Kept free of three-gpu-pathtracer imports so it can be unit-tested cleanly in vitest
 * and shared without pulling the path tracer into the main viewer chunk.
 */
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";

export const MAX_RENDER_TRIANGLES = 3_000_000;

export type MaterialPresetKey =
  | "glass"
  | "concrete"
  | "metal"
  | "timber"
  | "plaster"
  | "landscape"
  | "default";

export interface MaterialPresetSpec {
  key: MaterialPresetKey;
  label: string;
  roughness: number;
  metalness: number;
  transmission: number;
  ior: number;
  thickness: number;
  fallbackColor: number;
  opacity: number;
  /** When true, prefer the viewer's existing colour if available. */
  preserveViewerColor: boolean;
}

export const MATERIAL_PRESETS: Record<MaterialPresetKey, MaterialPresetSpec> = {
  glass: {
    key: "glass",
    label: "Glass",
    roughness: 0.06,
    metalness: 0.0,
    transmission: 0.86,
    ior: 1.52,
    thickness: 0.15,
    fallbackColor: 0xdbeafe,
    opacity: 1.0,
    preserveViewerColor: true,
  },
  concrete: {
    key: "concrete",
    label: "Concrete",
    roughness: 0.84,
    metalness: 0.0,
    transmission: 0.0,
    ior: 1.5,
    thickness: 0.0,
    fallbackColor: 0xb8bcc2,
    opacity: 1.0,
    preserveViewerColor: true,
  },
  metal: {
    key: "metal",
    label: "Metal",
    roughness: 0.28,
    metalness: 0.88,
    transmission: 0.0,
    ior: 1.5,
    thickness: 0.0,
    fallbackColor: 0x9aa4b2,
    opacity: 1.0,
    preserveViewerColor: true,
  },
  timber: {
    key: "timber",
    label: "Timber",
    roughness: 0.68,
    metalness: 0.0,
    transmission: 0.0,
    ior: 1.5,
    thickness: 0.0,
    fallbackColor: 0x9c6f44,
    opacity: 1.0,
    preserveViewerColor: true,
  },
  plaster: {
    key: "plaster",
    label: "Render / Plaster",
    roughness: 0.78,
    metalness: 0.0,
    transmission: 0.0,
    ior: 1.5,
    thickness: 0.0,
    fallbackColor: 0xe6e1d6,
    opacity: 1.0,
    preserveViewerColor: true,
  },
  landscape: {
    key: "landscape",
    label: "Landscape",
    roughness: 0.92,
    metalness: 0.0,
    transmission: 0.0,
    ior: 1.5,
    thickness: 0.0,
    fallbackColor: 0x769460,
    opacity: 1.0,
    preserveViewerColor: true,
  },
  default: {
    key: "default",
    label: "Default",
    roughness: 0.65,
    metalness: 0.05,
    transmission: 0.0,
    ior: 1.5,
    thickness: 0.0,
    fallbackColor: 0xcbd5e1,
    opacity: 1.0,
    preserveViewerColor: true,
  },
};

const NAME_RULES: Array<[RegExp, MaterialPresetKey]> = [
  [/\b(glass|glaz(ing|ed)|curtain[\s_-]*wall|window[\s_-]*pane|mirror|acrylic|polycarbonate)\b/i, "glass"],
  [/\b(concrete|cement|precast|mortar|screed|grout|terrazzo|aggregate)\b/i, "concrete"],
  [/\b(steel|alumin(i?um)|metal|iron|brass|copper|bronze|titanium|zinc|chrome|stainless|anodized|cladding[\s_-]*metal)\b/i, "metal"],
  [/\b(wood|timber|oak|pine|teak|walnut|cedar|plywood|lumber|parquet|bamboo|veneer|mdf)\b/i, "timber"],
  [/\b(plaster|stucco|render|gypsum|drywall|paint(ed)?|masonry|brick|stone|limestone|sandstone|travertine|marble|granite|ceramic|tile)\b/i, "plaster"],
  [/\b(grass|lawn|soil|earth|turf|plant|tree|foliage|shrub|landscape|paving|gravel|sand|mulch|garden|park)\b/i, "landscape"],
];

const IFC_CLASS_RULES: Record<string, MaterialPresetKey> = {
  IFCWINDOW: "glass",
  IFCCURTAINWALL: "glass",
  IFCBEAM: "concrete",
  IFCCOLUMN: "concrete",
  IFCSLAB: "concrete",
  IFCFOOTING: "concrete",
  IFCPILE: "concrete",
  IFCSTAIR: "concrete",
  IFCSTAIRFLIGHT: "concrete",
  IFCRAMP: "concrete",
  IFCRAMPFLIGHT: "concrete",
  IFCRAILING: "metal",
  IFCMEMBER: "metal",
  IFCPLATE: "metal",
  IFCMECHANICALFASTENER: "metal",
  IFCPIPESEGMENT: "metal",
  IFCDUCTSEGMENT: "metal",
  IFCDOOR: "timber",
  IFCFURNISHINGELEMENT: "timber",
  IFCFURNITURE: "timber",
  IFCWALL: "plaster",
  IFCWALLSTANDARDCASE: "plaster",
  IFCCOVERING: "plaster",
  IFCROOF: "plaster",
  IFCSITE: "landscape",
  IFCGEOGRAPHICELEMENT: "landscape",
};

/**
 * Map an IFC class and/or material name to a PBR material preset.
 * Material name takes precedence over IFC class when present.
 * Returns "default" when neither matches (never invents material data).
 */
export function classifyMaterial(
  ifcClass?: string | null,
  materialName?: string | null
): MaterialPresetKey {
  const mat = (materialName || "").trim();
  if (mat) {
    for (const [pattern, preset] of NAME_RULES) {
      if (pattern.test(mat)) return preset;
    }
  }
  const cls = (ifcClass || "").trim().toUpperCase();
  if (cls && cls in IFC_CLASS_RULES) {
    return IFC_CLASS_RULES[cls];
  }
  return "default";
}

export function buildPbrMaterial(
  presetKey: MaterialPresetKey,
  viewerColorHex?: number | null,
  viewerOpacity?: number | null
): THREE.MeshStandardMaterial | THREE.MeshPhysicalMaterial {
  const spec = MATERIAL_PRESETS[presetKey] ?? MATERIAL_PRESETS.default;
  const color = new THREE.Color(
    spec.preserveViewerColor && viewerColorHex !== null && viewerColorHex !== undefined
      ? viewerColorHex
      : spec.fallbackColor
  );

  // Treat very low-opacity glass/elements gracefully
  const opacity =
    viewerOpacity !== null && viewerOpacity !== undefined && Number.isFinite(viewerOpacity)
      ? Math.max(0.05, Math.min(1.0, viewerOpacity))
      : spec.opacity;

  if (presetKey === "glass" || (presetKey === "default" && opacity < 0.85)) {
    // Slightly brighten dark tinted glass so daylight still passes through cleanly
    const glassColor = color.clone().lerp(new THREE.Color(0xeef6ff), 0.35);
    return new THREE.MeshPhysicalMaterial({
      color: glassColor,
      roughness: presetKey === "glass" ? spec.roughness : 0.12,
      metalness: 0.0,
      transmission: presetKey === "glass" ? spec.transmission : Math.max(0.5, 1.0 - opacity),
      ior: spec.ior,
      thickness: spec.thickness || 0.12,
      transparent: false,
      opacity: 1.0,
      side: THREE.DoubleSide,
    });
  }

  return new THREE.MeshStandardMaterial({
    color,
    roughness: spec.roughness,
    metalness: spec.metalness,
    side: THREE.DoubleSide,
  });
}

export class TooManyTrianglesError extends Error {
  public readonly triangleCount: number;
  public readonly maxTriangles: number;

  constructor(triangleCount: number, maxTriangles: number) {
    super("Too much is visible to render. Hide models or zoom in.");
    this.name = "TooManyTrianglesError";
    this.triangleCount = triangleCount;
    this.maxTriangles = maxTriangles;
  }
}

export interface FragmentMeshDataLike {
  transform?: THREE.Matrix4 | { elements: ArrayLike<number> };
  indices?: Uint8Array | Uint16Array | Uint32Array | number[];
  positions?: Float32Array | Float64Array | number[];
  normals?: Int16Array | Float32Array | number[];
  localId?: number;
}

export interface FragmentMaterialGroupLike {
  definition: {
    color?: THREE.Color | { r: number; g: number; b: number } | number;
    opacity?: number;
    transparent?: boolean;
  };
  localIds: number[];
}

export interface ExtractableFragmentModel {
  modelId: number;
  visible: boolean;
  matrixWorld: THREE.Matrix4;
  getItemsIdsWithGeometry: () => Promise<number[]>;
  getVisible: (localIds: number[]) => Promise<boolean[]>;
  getItemsWithGeometryCategories?: () => Promise<(string | null)[]>;
  getItemsMaterialDefinition?: (localIds: number[]) => Promise<FragmentMaterialGroupLike[]>;
  getItemsGeometry: (localIds: number[]) => Promise<FragmentMeshDataLike[][]>;
  /** Optional map of localId -> material name if already known. */
  materialNames?: Map<number, string>;
}

export interface ExtractSceneOptions {
  models: ExtractableFragmentModel[];
  /** Optional extra plain THREE.Object3D roots (e.g., concept massing/gardens). */
  extraObjects?: THREE.Object3D[];
  /** Optional active section plane; geometry on the negative side is clipped away. */
  sectionPlane?: THREE.Plane | null;
  /** Maximum allowed triangle count before refusing. Defaults to 3,000,000. */
  maxTriangles?: number;
  /** Add a subtle matte ground plane beneath the scene bounds for realistic shadows. */
  includeGroundPlane?: boolean;
  /** Abort signal so cancellation works during extraction. */
  signal?: AbortSignal;
  /** Optional progress callback during extraction. */
  onProgress?: (info: { modelsDone: number; totalModels: number; triangles: number }) => void;
}

export interface ExtractedRenderScene {
  scene: THREE.Scene;
  geometries: THREE.BufferGeometry[];
  materials: THREE.Material[];
  textures: THREE.Texture[];
  triangleCount: number;
  meshCount: number;
  bounds: THREE.Box3;
  extractMs: number;
}

export interface DisposableRenderBundle {
  geometries?: THREE.BufferGeometry[];
  materials?: THREE.Material[];
  textures?: THREE.Texture[];
  renderTargets?: THREE.WebGLRenderTarget[];
  bvhHolder?: { dispose?: () => void; geometry?: THREE.BufferGeometry; bvh?: any } | null;
  pathTracer?: { dispose?: () => void } | null;
  renderer?: THREE.WebGLRenderer | null;
}

export interface DisposalReport {
  geometries: number;
  materials: number;
  textures: number;
  renderTargets: number;
  bvhDisposed: boolean;
  pathTracerDisposed: boolean;
  rendererDisposed: boolean;
}

/** Dispose every tracked geometry, material, texture, render target, BVH, and renderer. */
export function disposeRenderResources(bundle: DisposableRenderBundle): DisposalReport {
  const report: DisposalReport = {
    geometries: 0,
    materials: 0,
    textures: 0,
    renderTargets: 0,
    bvhDisposed: false,
    pathTracerDisposed: false,
    rendererDisposed: false,
  };

  if (bundle.pathTracer) {
    try {
      const pt = bundle.pathTracer as any;
      if (pt._lowResPathTracer?.dispose) pt._lowResPathTracer.dispose();
      if (pt._colorBackground?.dispose) pt._colorBackground.dispose();
      if (pt._internalBackground?.dispose) pt._internalBackground.dispose();
      if (pt._generator?.geometry?.disposeBoundsTree) {
        pt._generator.geometry.disposeBoundsTree();
        report.bvhDisposed = true;
      }
      if (pt._generator?.geometry?.dispose) {
        pt._generator.geometry.dispose();
      }
      if (pt._generator) pt._generator.bvh = null;
      if (pt.dispose) pt.dispose();
      report.pathTracerDisposed = true;
    } catch (_) {}
  }

  if (bundle.bvhHolder) {
    try {
      if (bundle.bvhHolder.geometry && typeof (bundle.bvhHolder.geometry as any).disposeBoundsTree === "function") {
        (bundle.bvhHolder.geometry as any).disposeBoundsTree();
      }
      if (bundle.bvhHolder.dispose) bundle.bvhHolder.dispose();
      bundle.bvhHolder.bvh = null;
      report.bvhDisposed = true;
    } catch (_) {}
  }

  const seenGeo = new Set<THREE.BufferGeometry>();
  for (const g of bundle.geometries || []) {
    if (!g || seenGeo.has(g)) continue;
    seenGeo.add(g);
    if (typeof (g as any).disposeBoundsTree === "function") {
      try { (g as any).disposeBoundsTree(); report.bvhDisposed = true; } catch (_) {}
    }
    try { g.dispose(); report.geometries++; } catch (_) {}
  }

  const seenMat = new Set<THREE.Material>();
  for (const m of bundle.materials || []) {
    if (!m || seenMat.has(m)) continue;
    seenMat.add(m);
    try { m.dispose(); report.materials++; } catch (_) {}
  }

  const seenTex = new Set<THREE.Texture>();
  for (const t of bundle.textures || []) {
    if (!t || seenTex.has(t)) continue;
    seenTex.add(t);
    try { t.dispose(); report.textures++; } catch (_) {}
  }

  const seenRt = new Set<THREE.WebGLRenderTarget>();
  for (const rt of bundle.renderTargets || []) {
    if (!rt || seenRt.has(rt)) continue;
    seenRt.add(rt);
    try { rt.dispose(); report.renderTargets++; } catch (_) {}
  }

  if (bundle.renderer) {
    try {
      bundle.renderer.dispose();
      try {
        const gl = bundle.renderer.getContext?.();
        gl?.getExtension?.("WEBGL_lose_context")?.loseContext();
      } catch (_) {}
      report.rendererDisposed = true;
    } catch (_) {}
  }

  return report;
}

function toMatrix4(m?: THREE.Matrix4 | { elements: ArrayLike<number> }): THREE.Matrix4 {
  const out = new THREE.Matrix4();
  if (!m) return out;
  if (m instanceof THREE.Matrix4) return out.copy(m);
  if (m.elements && m.elements.length === 16) {
    out.fromArray(Array.from(m.elements));
  }
  return out;
}

function colorToHex(c?: THREE.Color | { r: number; g: number; b: number } | number): number | null {
  if (c === undefined || c === null) return null;
  if (typeof c === "number") return c & 0xffffff;
  if (c instanceof THREE.Color) return c.getHex();
  if (typeof c.r === "number" && typeof c.g === "number" && typeof c.b === "number") {
    return new THREE.Color(c.r, c.g, c.b).getHex();
  }
  return null;
}

/**
 * Clip a single triangle (a, b, c) with normals (na, nb, nc) against `plane`,
 * keeping the half-space where `plane.distanceToPoint(p) >= 0`.
 * Appends 0, 1, or 2 resulting triangles into `outPos` and `outNorm`.
 */
function clipTriangleAgainstPlane(
  plane: THREE.Plane,
  ax: number, ay: number, az: number,
  bx: number, by: number, bz: number,
  cx: number, cy: number, cz: number,
  nax: number, nay: number, naz: number,
  nbx: number, nby: number, nbz: number,
  ncx: number, ncy: number, ncz: number,
  outPos: number[],
  outNorm: number[]
): number {
  const da = plane.normal.x * ax + plane.normal.y * ay + plane.normal.z * az + plane.constant;
  const db = plane.normal.x * bx + plane.normal.y * by + plane.normal.z * bz + plane.constant;
  const dc = plane.normal.x * cx + plane.normal.y * cy + plane.normal.z * cz + plane.constant;

  const ina = da >= 0;
  const inb = db >= 0;
  const inc = dc >= 0;
  const count = (ina ? 1 : 0) + (inb ? 1 : 0) + (inc ? 1 : 0);

  if (count === 0) return 0;
  if (count === 3) {
    outPos.push(ax, ay, az, bx, by, bz, cx, cy, cz);
    outNorm.push(nax, nay, naz, nbx, nby, nbz, ncx, ncy, ncz);
    return 1;
  }

  // Sutherland-Hodgman polygon clip against the single plane
  const verts = [
    { x: ax, y: ay, z: az, nx: nax, ny: nay, nz: naz, d: da },
    { x: bx, y: by, z: bz, nx: nbx, ny: nby, nz: nbz, d: db },
    { x: cx, y: cy, z: cz, nx: ncx, ny: ncy, nz: ncz, d: dc },
  ];
  const poly: Array<{ x: number; y: number; z: number; nx: number; ny: number; nz: number }> = [];
  for (let i = 0; i < 3; i++) {
    const cur = verts[i];
    const nxt = verts[(i + 1) % 3];
    const curIn = cur.d >= 0;
    const nxtIn = nxt.d >= 0;
    if (curIn) poly.push(cur);
    if (curIn !== nxtIn) {
      const denom = cur.d - nxt.d;
      const t = Math.abs(denom) > 1e-12 ? cur.d / denom : 0.5;
      const nx = cur.nx + (nxt.nx - cur.nx) * t;
      const ny = cur.ny + (nxt.ny - cur.ny) * t;
      const nz = cur.nz + (nxt.nz - cur.nz) * t;
      const nl = Math.hypot(nx, ny, nz) || 1;
      poly.push({
        x: cur.x + (nxt.x - cur.x) * t,
        y: cur.y + (nxt.y - cur.y) * t,
        z: cur.z + (nxt.z - cur.z) * t,
        nx: nx / nl,
        ny: ny / nl,
        nz: nz / nl,
      });
    }
  }

  let tris = 0;
  for (let i = 1; i + 1 < poly.length; i++) {
    const p0 = poly[0];
    const p1 = poly[i];
    const p2 = poly[i + 1];
    outPos.push(p0.x, p0.y, p0.z, p1.x, p1.y, p1.z, p2.x, p2.y, p2.z);
    outNorm.push(p0.nx, p0.ny, p0.nz, p1.nx, p1.ny, p1.nz, p2.nx, p2.ny, p2.nz);
    tris++;
  }
  return tris;
}

/** Convert one raw Fragment MeshData into a world-space non-indexed BufferGeometry (position + normal + uv). */
function meshDataToWorldGeometry(
  md: FragmentMeshDataLike,
  modelMatrixWorld: THREE.Matrix4,
  sectionPlane: THREE.Plane | null
): { geometry: THREE.BufferGeometry; triangles: number } | null {
  const pos = md.positions;
  if (!pos || pos.length < 9) return null;

  const worldMat = new THREE.Matrix4().multiplyMatrices(modelMatrixWorld, toMatrix4(md.transform));
  const normalMat = new THREE.Matrix3().getNormalMatrix(worldMat);

  const srcIndices = md.indices;
  const vertCount = Math.floor(pos.length / 3);
  const rawNormals = md.normals;
  const isInt16Normals = rawNormals instanceof Int16Array;

  const idxLen = srcIndices ? srcIndices.length : vertCount;
  const triCount = Math.floor(idxLen / 3);
  if (triCount <= 0) return null;

  const vA = new THREE.Vector3();
  const vB = new THREE.Vector3();
  const vC = new THREE.Vector3();
  const nA = new THREE.Vector3();
  const nB = new THREE.Vector3();
  const nC = new THREE.Vector3();
  const edge1 = new THREE.Vector3();
  const edge2 = new THREE.Vector3();

  const readNormal = (idx: number, target: THREE.Vector3): boolean => {
    if (!rawNormals || idx * 3 + 2 >= rawNormals.length) return false;
    const scale = isInt16Normals ? 1 / 32767 : 1;
    target.set(rawNormals[idx * 3] * scale, rawNormals[idx * 3 + 1] * scale, rawNormals[idx * 3 + 2] * scale);
    if (target.lengthSq() < 1e-8) return false;
    target.applyMatrix3(normalMat).normalize();
    return true;
  };

  if (!sectionPlane) {
    const outPos = new Float32Array(triCount * 9);
    const outNorm = new Float32Array(triCount * 9);
    let keptTris = 0;

    for (let t = 0; t < triCount; t++) {
      const i0 = srcIndices ? srcIndices[t * 3] : t * 3;
      const i1 = srcIndices ? srcIndices[t * 3 + 1] : t * 3 + 1;
      const i2 = srcIndices ? srcIndices[t * 3 + 2] : t * 3 + 2;
      if (i0 >= vertCount || i1 >= vertCount || i2 >= vertCount) continue;

      vA.set(pos[i0 * 3], pos[i0 * 3 + 1], pos[i0 * 3 + 2]).applyMatrix4(worldMat);
      vB.set(pos[i1 * 3], pos[i1 * 3 + 1], pos[i1 * 3 + 2]).applyMatrix4(worldMat);
      vC.set(pos[i2 * 3], pos[i2 * 3 + 1], pos[i2 * 3 + 2]).applyMatrix4(worldMat);

      if (!Number.isFinite(vA.x) || !Number.isFinite(vB.x) || !Number.isFinite(vC.x)) continue;

      const hasN = readNormal(i0, nA) && readNormal(i1, nB) && readNormal(i2, nC);
      if (!hasN) {
        edge1.subVectors(vB, vA);
        edge2.subVectors(vC, vA);
        nA.crossVectors(edge1, edge2);
        if (nA.lengthSq() < 1e-12) continue;
        nA.normalize();
        nB.copy(nA);
        nC.copy(nA);
      }

      const o = keptTris * 9;
      outPos[o] = vA.x; outPos[o + 1] = vA.y; outPos[o + 2] = vA.z;
      outPos[o + 3] = vB.x; outPos[o + 4] = vB.y; outPos[o + 5] = vB.z;
      outPos[o + 6] = vC.x; outPos[o + 7] = vC.y; outPos[o + 8] = vC.z;

      outNorm[o] = nA.x; outNorm[o + 1] = nA.y; outNorm[o + 2] = nA.z;
      outNorm[o + 3] = nB.x; outNorm[o + 4] = nB.y; outNorm[o + 5] = nB.z;
      outNorm[o + 6] = nC.x; outNorm[o + 7] = nC.y; outNorm[o + 8] = nC.z;
      keptTris++;
    }

    if (keptTris === 0) return null;
    const finalPos = keptTris === triCount ? outPos : outPos.subarray(0, keptTris * 9);
    const finalNorm = keptTris === triCount ? outNorm : outNorm.subarray(0, keptTris * 9);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(finalPos), 3));
    geo.setAttribute("normal", new THREE.BufferAttribute(new Float32Array(finalNorm), 3));
    return { geometry: geo, triangles: keptTris };
  }

  // With section plane clipping
  const outPosArr: number[] = [];
  const outNormArr: number[] = [];
  let keptTris = 0;

  for (let t = 0; t < triCount; t++) {
    const i0 = srcIndices ? srcIndices[t * 3] : t * 3;
    const i1 = srcIndices ? srcIndices[t * 3 + 1] : t * 3 + 1;
    const i2 = srcIndices ? srcIndices[t * 3 + 2] : t * 3 + 2;
    if (i0 >= vertCount || i1 >= vertCount || i2 >= vertCount) continue;

    vA.set(pos[i0 * 3], pos[i0 * 3 + 1], pos[i0 * 3 + 2]).applyMatrix4(worldMat);
    vB.set(pos[i1 * 3], pos[i1 * 3 + 1], pos[i1 * 3 + 2]).applyMatrix4(worldMat);
    vC.set(pos[i2 * 3], pos[i2 * 3 + 1], pos[i2 * 3 + 2]).applyMatrix4(worldMat);
    if (!Number.isFinite(vA.x) || !Number.isFinite(vB.x) || !Number.isFinite(vC.x)) continue;

    const hasN = readNormal(i0, nA) && readNormal(i1, nB) && readNormal(i2, nC);
    if (!hasN) {
      edge1.subVectors(vB, vA);
      edge2.subVectors(vC, vA);
      nA.crossVectors(edge1, edge2);
      if (nA.lengthSq() < 1e-12) continue;
      nA.normalize();
      nB.copy(nA);
      nC.copy(nA);
    }

    keptTris += clipTriangleAgainstPlane(
      sectionPlane,
      vA.x, vA.y, vA.z,
      vB.x, vB.y, vB.z,
      vC.x, vC.y, vC.z,
      nA.x, nA.y, nA.z,
      nB.x, nB.y, nB.z,
      nC.x, nC.y, nC.z,
      outPosArr,
      outNormArr
    );
  }

  if (keptTris === 0) return null;
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(outPosArr), 3));
  geo.setAttribute("normal", new THREE.BufferAttribute(new Float32Array(outNormArr), 3));
  return { geometry: geo, triangles: keptTris };
}

/** Extract a plain THREE.Mesh into a world-space non-indexed BufferGeometry (position + normal). */
function plainMeshToWorldGeometry(
  mesh: THREE.Mesh,
  sectionPlane: THREE.Plane | null
): { geometry: THREE.BufferGeometry; triangles: number } | null {
  const src = mesh.geometry;
  if (!src) return null;
  const posAttr = src.getAttribute("position");
  if (!posAttr || posAttr.count < 3) return null;

  mesh.updateMatrixWorld(true);
  const posArr = new Float32Array(posAttr.count * 3);
  for (let i = 0; i < posAttr.count; i++) {
    posArr[i * 3] = posAttr.getX(i);
    posArr[i * 3 + 1] = posAttr.getY(i);
    posArr[i * 3 + 2] = posAttr.getZ(i);
  }
  const normAttr = src.getAttribute("normal");
  let normArr: Float32Array | undefined;
  if (normAttr && normAttr.count === posAttr.count) {
    normArr = new Float32Array(normAttr.count * 3);
    for (let i = 0; i < normAttr.count; i++) {
      normArr[i * 3] = normAttr.getX(i);
      normArr[i * 3 + 1] = normAttr.getY(i);
      normArr[i * 3 + 2] = normAttr.getZ(i);
    }
  }
  const idx = src.getIndex();
  const indices = idx ? (idx.array as Uint16Array | Uint32Array) : undefined;

  return meshDataToWorldGeometry(
    { positions: posArr, normals: normArr, indices },
    mesh.matrixWorld,
    sectionPlane
  );
}

/**
 * Extract all currently visible items from loaded Fragment models and optional extra Three.js objects
 * into a clean static THREE.Scene merged per PBR material bucket.
 *
 * Enforces `maxTriangles` (default 3,000,000) before merging so the browser tab never freezes.
 */
export async function extractVisibleScene(
  options: ExtractSceneOptions
): Promise<ExtractedRenderScene> {
  const t0 = performance.now();
  const maxTriangles = options.maxTriangles ?? MAX_RENDER_TRIANGLES;
  const sectionPlane = options.sectionPlane ?? null;
  const includeGroundPlane = options.includeGroundPlane !== false;

  interface Bucket {
    preset: MaterialPresetKey;
    colorHex: number | null;
    opacity: number | null;
    geometries: THREE.BufferGeometry[];
  }
  const buckets = new Map<string, Bucket>();
  const allTempGeos: THREE.BufferGeometry[] = [];
  let totalTriangles = 0;

  const cleanupOnAbortOrLimit = () => {
    for (const g of allTempGeos) {
      try { g.dispose(); } catch (_) {}
    }
    allTempGeos.length = 0;
    buckets.clear();
  };

  const addToBucket = (
    preset: MaterialPresetKey,
    colorHex: number | null,
    opacity: number | null,
    geo: THREE.BufferGeometry,
    triangles: number
  ) => {
    totalTriangles += triangles;
    if (totalTriangles > maxTriangles) {
      try { geo.dispose(); } catch (_) {}
      cleanupOnAbortOrLimit();
      throw new TooManyTrianglesError(totalTriangles, maxTriangles);
    }
    allTempGeos.push(geo);
    const opBucket = opacity === null ? "10" : String(Math.round(opacity * 10));
    const key = `${preset}|${colorHex === null ? "none" : colorHex.toString(16)}|${opBucket}`;
    let b = buckets.get(key);
    if (!b) {
      b = { preset, colorHex, opacity, geometries: [] };
      buckets.set(key, b);
    }
    b.geometries.push(geo);
  };

  const checkAborted = () => {
    if (options.signal?.aborted) {
      cleanupOnAbortOrLimit();
      const err = new Error("Render cancelled");
      err.name = "AbortError";
      throw err;
    }
  };

  const visibleModels = options.models.filter((m) => m.visible !== false);
  const CHUNK_SIZE = 400;

  for (let mi = 0; mi < visibleModels.length; mi++) {
    checkAborted();
    const model = visibleModels[mi];
    const allIds = await model.getItemsIdsWithGeometry();
    if (!allIds || allIds.length === 0) {
      options.onProgress?.({ modelsDone: mi + 1, totalModels: visibleModels.length, triangles: totalTriangles });
      continue;
    }

    const visFlags = await model.getVisible(allIds);
    const categories = model.getItemsWithGeometryCategories
      ? await model.getItemsWithGeometryCategories()
      : [];

    const visibleIds: number[] = [];
    const categoryById = new Map<number, string | null>();
    for (let i = 0; i < allIds.length; i++) {
      if (visFlags[i]) {
        const lid = allIds[i];
        visibleIds.push(lid);
        categoryById.set(lid, categories[i] ?? null);
      }
    }

    if (visibleIds.length === 0) {
      options.onProgress?.({ modelsDone: mi + 1, totalModels: visibleModels.length, triangles: totalTriangles });
      continue;
    }

    // Read viewer colours/opacities for visible items
    const matById = new Map<number, { colorHex: number | null; opacity: number | null }>();
    if (model.getItemsMaterialDefinition) {
      try {
        const defs = await model.getItemsMaterialDefinition(visibleIds);
        for (const group of defs || []) {
          const hex = colorToHex(group.definition?.color);
          const opacity = typeof group.definition?.opacity === "number" ? group.definition.opacity : null;
          for (const lid of group.localIds || []) {
            matById.set(lid, { colorHex: hex, opacity });
          }
        }
      } catch (_) {}
    }

    // Extract geometry in chunks so the UI thread stays responsive
    for (let start = 0; start < visibleIds.length; start += CHUNK_SIZE) {
      checkAborted();
      const chunkIds = visibleIds.slice(start, start + CHUNK_SIZE);
      const geomArrays = await model.getItemsGeometry(chunkIds);

      for (let i = 0; i < chunkIds.length; i++) {
        const lid = chunkIds[i];
        const meshList = geomArrays[i];
        if (!meshList || meshList.length === 0) continue;

        const cls = categoryById.get(lid) ?? null;
        const matName = model.materialNames?.get(lid) ?? null;
        const preset = classifyMaterial(cls, matName);
        const viewerMat = matById.get(lid);

        for (const md of meshList) {
          // Quick pre-check on triangle count before allocation
          const approxTris = Math.floor(
            (md.indices ? md.indices.length : (md.positions?.length || 0) / 3) / 3
          );
          if (!sectionPlane && totalTriangles + approxTris > maxTriangles) {
            cleanupOnAbortOrLimit();
            throw new TooManyTrianglesError(totalTriangles + approxTris, maxTriangles);
          }

          const converted = meshDataToWorldGeometry(md, model.matrixWorld, sectionPlane);
          if (!converted) continue;
          addToBucket(
            preset,
            viewerMat?.colorHex ?? null,
            viewerMat?.opacity ?? null,
            converted.geometry,
            converted.triangles
          );
        }
      }

      // Yield to the event loop between chunks
      await new Promise((r) => setTimeout(r, 0));
    }

    options.onProgress?.({ modelsDone: mi + 1, totalModels: visibleModels.length, triangles: totalTriangles });
  }

  // Extract optional plain THREE.Object3D meshes (e.g., concept massing/gardens)
  for (const root of options.extraObjects || []) {
    checkAborted();
    if (!root || !root.visible) continue;
    root.traverse((obj) => {
      if (!obj.visible) return;
      const mesh = obj as THREE.Mesh;
      if (!mesh.isMesh || !mesh.geometry) return;
      // Skip helpers, sky, grid, and selection overlays
      if (obj.name && /^(mt_sky|mt_starfield|mt_ground_shadow|mt_placeholders|mt_measurements)/.test(obj.name)) {
        return;
      }
      const mat = Array.isArray(mesh.material) ? mesh.material[0] : mesh.material;
      const matName = (mat as any)?.name || obj.name || "";
      const preset = classifyMaterial(null, matName);
      const colorHex = colorToHex((mat as any)?.color);
      const opacity = typeof (mat as any)?.opacity === "number" ? (mat as any).opacity : null;

      const converted = plainMeshToWorldGeometry(mesh, sectionPlane);
      if (!converted) return;
      addToBucket(preset, colorHex, opacity, converted.geometry, converted.triangles);
    });
  }

  checkAborted();

  // Merge geometries per material bucket
  const scene = new THREE.Scene();
  const mergedGeometries: THREE.BufferGeometry[] = [];
  const materials: THREE.Material[] = [];
  const bounds = new THREE.Box3();

  for (const bucket of buckets.values()) {
    if (bucket.geometries.length === 0) continue;
    const merged =
      bucket.geometries.length === 1
        ? bucket.geometries[0].clone()
        : mergeGeometries(bucket.geometries, false);

    // Dispose temporary unmerged buffers immediately
    for (const g of bucket.geometries) {
      try { g.dispose(); } catch (_) {}
    }

    if (!merged) continue;
    merged.computeBoundingBox();
    if (merged.boundingBox && !merged.boundingBox.isEmpty()) {
      bounds.union(merged.boundingBox);
    }

    const material = buildPbrMaterial(bucket.preset, bucket.colorHex, bucket.opacity);
    const mesh = new THREE.Mesh(merged, material);
    mesh.name = `render_${bucket.preset}`;
    scene.add(mesh);

    mergedGeometries.push(merged);
    materials.push(material);
  }
  allTempGeos.length = 0;

  // Add subtle matte ground plane beneath the model for natural bounce & contact shadows.
  // Subdivided into a grid so no single triangle is huge (prevents 32-bit float BVH ray self-intersection).
  if (includeGroundPlane && !bounds.isEmpty() && Number.isFinite(bounds.min.y)) {
    const size = bounds.getSize(new THREE.Vector3());
    const center = bounds.getCenter(new THREE.Vector3());
    const span = Math.min(Math.max(size.x, size.z, 60) * 3, 600);
    const groundGeo = new THREE.PlaneGeometry(span, span, 24, 24);
    groundGeo.rotateX(-Math.PI / 2);
    groundGeo.translate(center.x, bounds.min.y - 0.05, center.z);
    // PlaneGeometry is indexed; convert to non-indexed so all scene geometries match cleanly
    const groundNonIndexed = groundGeo.toNonIndexed();
    groundGeo.dispose();
    groundNonIndexed.deleteAttribute("uv");

    const groundMat = new THREE.MeshStandardMaterial({
      color: 0xd8d3c8,
      roughness: 0.92,
      metalness: 0.0,
      side: THREE.FrontSide,
    });
    const groundMesh = new THREE.Mesh(groundNonIndexed, groundMat);
    groundMesh.name = "render_ground";
    scene.add(groundMesh);
    mergedGeometries.push(groundNonIndexed);
    materials.push(groundMat);
  }

  return {
    scene,
    geometries: mergedGeometries,
    materials,
    textures: [],
    triangleCount: totalTriangles,
    meshCount: mergedGeometries.length,
    bounds,
    extractMs: performance.now() - t0,
  };
}
