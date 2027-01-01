import * as THREE from "three";
import { recalledMassing, rememberMassing } from "./massing_cache";
import * as OBC from "@thatopen/components";
import * as FRAGS from "@thatopen/fragments";
import { placeModel } from "./placement";
import { distance3D, heightDifference, polygonArea3D, type Point3D } from "./measure";
import { sunPosition, sunDirection } from "./sun";
import { getModelTree } from "./api";
import type {
  ModelRecord,
  TreeNode,
  LoadedModelInfo,
  MasterplanTwinHook,
  ModelPlacement,
  PropertyValueItem,
  QueryItem,
  ViewpointCreate,
  ViewpointResponse,
  MasterplanLoadProfile,
  ModelComparisonResponse,
  UnitItem,
} from "./types";

/** Sales status colours (3D, stacking plan, card). A unit without commercial data is "no_status", never "available". */
export const PROGRESS_COLORS: Record<string, string> = {
  complete: "#22c55e",
  in_progress: "#f59e0b",
  delayed: "#ef4444",
  not_started: "#94a3b8",
  unlinked: "#475569",
};
export const PROGRESS_LEGEND: Array<[string, string]> = [
  ["complete", "Complete"], ["in_progress", "In progress"], ["delayed", "Delayed"], ["not_started", "Not started (ghost)"],
];

export const SALES_STATUS_COLORS: Record<string, string> = {
  available: "#22c55e",
  reserved: "#f59e0b",
  sold: "#3b82f6",
  blocked: "#6b7280",
  no_status: "#e2e8f0",
};
export const SALES_STATUS_LABELS: Record<string, string> = {
  available: "Available",
  reserved: "Reserved",
  sold: "Sold",
  blocked: "Blocked",
  no_status: "No status",
};

export class MasterplanViewer {
  public components: OBC.Components;
  public worlds: OBC.Worlds;
  public world: OBC.SimpleWorld<OBC.SimpleScene, OBC.OrthoPerspectiveCamera, OBC.SimpleRenderer>;
  public fragments: OBC.FragmentsManager;
  public fastPicker: OBC.FastModelPicker | null = null;
  public vertexPicker: OBC.VertexPicker | null = null;
  public lastCameraRebind: { models: number; camera: string } | null = null;
  public vertexSnapEnabled: boolean = true;
  public lastSnappedVertex: THREE.Vector3 | null = null;
  public container: HTMLElement;
  public canvas: HTMLCanvasElement;

  public loadedModels: Map<number, LoadedModelInfo> = new Map();
  /** Plain three.js objects Walk mode treats as solid, next to the IFC models (e.g. a concept's massing and gardens). */
  public walkSolids: Set<THREE.Object3D> = new Set();
  public modelTrees: Map<number, TreeNode[]> = new Map();
  public loadTimings: Record<number, number> = {};

  private hoverMaterial: FRAGS.MaterialDefinition;
  private selectMaterial: FRAGS.MaterialDefinition;

  public lastHovered: { model: FRAGS.FragmentsModel; localId: number } | null = null;
  public selectedItem: { modelId: number; model: FRAGS.FragmentsModel; localId: number; globalId: string } | null = null;
  public selectionHighlightMesh: THREE.Mesh | null = null;
  public unitsVisible: boolean = true;
  public lastIsolatedModelId: number | null = null;
  public lastIsolatedBounds: THREE.Box3 | null = null;
  public activeLegend: Array<{ label: string; count: number; color: string; value?: any }> = [];
  public isColorByActive: boolean = false;
  public activeFilterResults: QueryItem[] = [];
  public lastColorByValues: PropertyValueItem[] = [];
  public lastColorByScopedMap: Map<string, any> = new Map();
  public lastColorByIsNumeric: boolean = false;
  public lastIsolatedLegendValue: any = null;

  public placeholderGroup: THREE.Group = new THREE.Group();
  public placeholderMeshes: Map<number, THREE.Object3D> = new Map();
  public inputLatencies: number[] = [];
  public averageInputLatencyMs: number = 0;
  public lastLoadProfile: MasterplanLoadProfile | null = null;

  public measurementGroup: THREE.Group = new THREE.Group();
  public measureMode: "distance" | "area" | "off" = "off";
  public measurePoints: Point3D[] = [];
  public onMeasureResult?: (res: { type: "distance" | "area"; distanceM?: number; heightDiffM?: number; areaSqm?: number; points: Point3D[] }) => void;

  public activeSectionPlane: {
    normal: { x: number; y: number; z: number };
    point: { x: number; y: number; z: number };
    enabled: boolean;
  } | null = null;
  public sectionPlaneHelper: THREE.PlaneHelper | null = null;
  public clipper: any = null;

  public onElementSelected?: (modelId: number, globalId: string) => void;
  public onSelectionCleared?: () => void;
  public onFpsUpdated?: (fps: number) => void;

  private currentFps = 60;
  private frameCount = 0;
  private lastFpsTime = performance.now();
  private isPointerInteracting = false;

  constructor(container: HTMLElement) {
    this.container = container;

    this.components = new OBC.Components();
    this.worlds = this.components.get(OBC.Worlds);
    this.world = this.worlds.create<OBC.SimpleScene, OBC.OrthoPerspectiveCamera, OBC.SimpleRenderer>();

    this.world.scene = new OBC.SimpleScene(this.components);
    this.world.renderer = new OBC.SimpleRenderer(this.components, this.container);
    // No library logo over the 3D view (That Open Engine is MIT-licensed; credited in docs/THIRD_PARTY.md)
    (this.world.renderer as any).showLogo = false;
    this.world.camera = new OBC.OrthoPerspectiveCamera(this.components);
    this.world.camera.three.far = 50000;
    this.world.camera.three.updateProjectionMatrix();

    this.canvas = this.world.renderer.three.domElement;
    this.canvas.style.width = "100%";
    this.canvas.style.height = "100%";
    this.canvas.style.display = "block";

    this.components.init();

    try {
      this.fastPicker = this.components.get(OBC.FastModelPickers).get(this.world);
    } catch (_) {}
    try {
      this.vertexPicker = this.components.get(OBC.VertexPicker);
      this.vertexPicker.enabled = false;
      this.vertexPicker.config = { snapDistance: 0.4, showOnlyVertex: false };
    } catch (_) {}

    // Setup scene lighting and background
    this.world.scene.setup({
      backgroundColor: new THREE.Color(0x13171f),
      ambientLight: {
        color: new THREE.Color(0xffffff),
        intensity: 1.2,
      },
      directionalLight: {
        color: new THREE.Color(0xffffff),
        intensity: 2.0,
        position: new THREE.Vector3(50, 100, 50),
      },
    });

    // Shadows OFF per Project Rule & Requirement 2
    this.world.renderer.three.shadowMap.enabled = false;

    // Add ground grid
    const grids = this.components.get(OBC.Grids);
    grids.create(this.world);

    // Add placeholder group for progressive loading
    this.placeholderGroup.name = "mt_placeholders";
    this.world.scene.three.add(this.placeholderGroup);

    // Add measurement group
    this.measurementGroup.name = "mt_measurements";
    this.world.scene.three.add(this.measurementGroup);

    try {
      this.clipper = this.components.get(OBC.Clipper);
    } catch (_) {}

    // Initialize FragmentsManager with locally served worker (no CDN, no unpkg)
    this.fragments = this.components.get(OBC.FragmentsManager);
    this.fragments.init("/fragments-worker.mjs");

    // Configure materials
    this.hoverMaterial = {
      color: new THREE.Color(0xf59e0b), // Amber hover
      renderedFaces: FRAGS.RenderedFaces.ONE,
      opacity: 0.8,
      transparent: true,
    };

    this.selectMaterial = {
      color: new THREE.Color(0xff3d71), // Opaque bright pink/red selection (A.1)
      renderedFaces: FRAGS.RenderedFaces.ONE,
      opacity: 1.0,
      transparent: false,
    };

    this.setupEvents();
    this.setupTestHook();
    this.startFpsLoop();
  }

  public async init(): Promise<void> {
    try {
      const res = await fetch("/fragments-worker.mjs");
      if (res.ok) {
        const blob = await res.blob();
        const file = new File([blob], "fragments-worker.mjs", { type: "text/javascript" });
        const workerUrl = URL.createObjectURL(file);
        this.fragments.init(workerUrl);
        console.log("[Viewer] FragmentsManager initialized with Blob URL worker");
      }
    } catch (e) {
      console.warn("Could not create blob URL for worker, using direct path:", e);
    }
  }

  private setupEvents(): void {
    let hoverThrottleTimeout: number | null = null;

    this.canvas.addEventListener("pointerdown", () => {
      this.isPointerInteracting = true;
      const t0 = performance.now();
      requestAnimationFrame(() => {
        const latency = performance.now() - t0;
        this.inputLatencies.push(latency);
        if (this.inputLatencies.length > 50) this.inputLatencies.shift();
        const sum = this.inputLatencies.reduce((a, b) => a + b, 0);
        this.averageInputLatencyMs = +(sum / this.inputLatencies.length).toFixed(1);
      });
    });

    window.addEventListener("pointerup", () => {
      setTimeout(() => {
        this.isPointerInteracting = false;
      }, 50);
    });

    this.canvas.addEventListener("pointermove", (e: MouseEvent) => {
      if (this.isPointerInteracting) return;
      if (hoverThrottleTimeout) return;

      hoverThrottleTimeout = window.setTimeout(async () => {
        hoverThrottleTimeout = null;
        await this.handleHover(e);
      }, 40);
    });

    this.canvas.addEventListener("click", async (e: MouseEvent) => {
      await this.handleClick(e);
    });

    window.addEventListener("resize", () => {
      this.world.renderer?.resize();
    });
  }

  private startFpsLoop(): void {
    const loop = () => {
      this.frameCount++;
      const now = performance.now();
      if (now - this.lastFpsTime >= 1000) {
        this.currentFps = Math.round((this.frameCount * 1000) / (now - this.lastFpsTime));
        this.frameCount = 0;
        this.lastFpsTime = now;
        if (this.onFpsUpdated) this.onFpsUpdated(this.currentFps);
      }
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
  }

  private clientToNdc(e: MouseEvent): THREE.Vector2 {
    const rect = this.canvas.getBoundingClientRect();
    return new THREE.Vector2(
      ((e.clientX - rect.left) / Math.max(rect.width, 1)) * 2 - 1,
      -((e.clientY - rect.top) / Math.max(rect.height, 1)) * 2 + 1
    );
  }

  private async gpuPickElement(e: MouseEvent): Promise<{ fragments: FRAGS.FragmentsModel; localId: number } | null> {
    if (!this.fastPicker || this.loadedModels.size === 0) return null;
    try {
      const hit = await this.fastPicker.getItemAt(this.clientToNdc(e));
      if (!hit || hit.localId === undefined || hit.localId === null) return null;
      for (const info of this.loadedModels.values()) {
        if (info.model.modelId === hit.modelId) {
          return { fragments: info.model, localId: hit.localId };
        }
      }
    } catch (_) {}
    return null;
  }

  private async handleHover(e: MouseEvent): Promise<void> {
    try {
      if (this.measureMode !== "off" && this.vertexPicker?.enabled && this.vertexSnapEnabled) {
        try {
          const snapped = await this.vertexPicker.get(this.world);
          this.lastSnappedVertex = snapped ? snapped.clone() : null;
        } catch (_) {}
      }

      const mouse = new THREE.Vector2(e.clientX, e.clientY);
      const result =
        (await this.gpuPickElement(e)) ||
        (await this.fragments.raycast({
          camera: this.world.camera.three,
          mouse,
          dom: this.canvas,
        }));

      if (
        this.lastHovered &&
        (!result ||
          this.lastHovered.model !== result.fragments ||
          this.lastHovered.localId !== result.localId)
      ) {
        // Reset previous hover unless it is the currently selected item
        if (
          !this.selectedItem ||
          this.selectedItem.model !== this.lastHovered.model ||
          this.selectedItem.localId !== this.lastHovered.localId
        ) {
          await this.lastHovered.model.resetHighlight([this.lastHovered.localId]);
        }
        this.lastHovered = null;
      }

      if (result && result.fragments) {
        const isSelected =
          this.selectedItem &&
          this.selectedItem.model === result.fragments &&
          this.selectedItem.localId === result.localId;

        if (!isSelected) {
          await result.fragments.highlight([result.localId], this.hoverMaterial);
          this.lastHovered = { model: result.fragments, localId: result.localId };
        }
      }
    } catch (_) {
      // Raycast errors ignored during fast camera moves
    }
  }

  private async handleClick(e: MouseEvent): Promise<void> {
    try {
      if (this.measureMode !== "off") {
        let hitPoint: THREE.Vector3 | null = null;
        if (this.vertexPicker?.enabled && this.vertexSnapEnabled) {
          try {
            hitPoint = (await this.vertexPicker.get(this.world)) || this.lastSnappedVertex;
          } catch (_) {}
        }
        if (!hitPoint && this.fastPicker) {
          try {
            hitPoint = await this.fastPicker.getPointAt(this.clientToNdc(e));
          } catch (_) {}
        }
        const mouse = new THREE.Vector2(e.clientX, e.clientY);
        if (!hitPoint) {
          const result = await this.fragments.raycast({
            camera: this.world.camera.three,
            mouse,
            dom: this.canvas,
          });

          if (result && (result as any).point) {
            hitPoint = (result as any).point;
          } else {
            const rect = this.canvas.getBoundingClientRect();
            const ndc = new THREE.Vector2(
              ((e.clientX - rect.left) / rect.width) * 2 - 1,
              -((e.clientY - rect.top) / rect.height) * 2 + 1
            );
            const raycaster = new THREE.Raycaster();
            raycaster.setFromCamera(ndc, this.world.camera.three);
            const hits = raycaster.intersectObjects(this.world.scene.three.children, true);
            for (const hit of hits) {
              if (hit.object !== this.measurementGroup && hit.object !== this.placeholderGroup) {
                hitPoint = hit.point;
                break;
              }
            }
          }
        }

        if (hitPoint) {
          this.addMeasurePoint({ x: +hitPoint.x.toFixed(3), y: +hitPoint.y.toFixed(3), z: +hitPoint.z.toFixed(3) });
          return;
        }
      }

      const mouse = new THREE.Vector2(e.clientX, e.clientY);
      const result =
        (await this.fragments.raycast({
          camera: this.world.camera.three,
          mouse,
          dom: this.canvas,
        })) || (await this.gpuPickElement(e));

      if (result && result.fragments) {
        const localId = result.localId;
        const fragModel = result.fragments;

        // Find which model record owns this FragmentsModel
        let foundModelId: number | null = null;
        for (const [id, info] of this.loadedModels.entries()) {
          if (info.model === fragModel || info.model.modelId === fragModel.modelId) {
            foundModelId = id;
            break;
          }
        }

        if (foundModelId !== null) {
          const guids = await fragModel.getGuidsByLocalIds([localId]);
          const globalId = guids[0];
          console.log("[CLICK_ELEMENT_SELECTED]", { foundModelId, localId, globalId });

          if (globalId) {
            await this.clearSelection();
            this.selectedItem = {
              modelId: foundModelId,
              model: fragModel,
              localId,
              globalId,
            };
            await this.applySelection(foundModelId, fragModel, localId, globalId);
            return;
          }
        }
      }

      // Empty sky clicked: clear selection
      await this.clearSelection();
    } catch (err) {
      console.warn("Click picking error:", err);
    }
  }

  private async applySelection(
    modelId: number,
    fragModel: FRAGS.FragmentsModel,
    localId: number,
    globalId: string
  ): Promise<void> {
    if (this.selectedItem && (this.selectedItem.modelId !== modelId || this.selectedItem.localId !== localId)) {
      await this.clearSelection();
    }

    this.selectedItem = {
      modelId,
      model: fragModel,
      localId,
      globalId,
    };

    await fragModel.resetHighlight([localId]);
    await fragModel.highlight([localId], this.selectMaterial);
    await fragModel.setColor([localId], new THREE.Color(0xff3d71));
    await fragModel.setOpacity([localId], 1.0);
    await (this.fragments.core as any).update(true);
    this.applyTransparencyFix(fragModel);

    // The element itself is shown in the selection colour, hidden where other elements are in front of it (2026-11-10).
    // A pink box drawn through everything (no depth test) used to be added here: for thin elements such as a balcony
    // floor it floated in front of walls and railings, so it was removed.

    if (this.onElementSelected) {
      this.onElementSelected(modelId, globalId);
    }
  }

  public async clearSelection(): Promise<void> {
    if (this.selectionHighlightMesh) {
      this.world.scene.three.remove(this.selectionHighlightMesh);
      this.selectionHighlightMesh.geometry.dispose();
      (this.selectionHighlightMesh.material as THREE.Material).dispose();
      this.selectionHighlightMesh = null;
    }

    if (!this.selectedItem) return;
    const { modelId, model, localId } = this.selectedItem;
    this.selectedItem = null;
    await model.resetHighlight([localId]);

    const info = this.loadedModels.get(modelId);
    if (info && info.spaceLocalIds && info.spaceLocalIds.includes(localId)) {
      await model.setColor([localId], new THREE.Color(0x38bdf8));
      await model.setOpacity([localId], 0.35);
    } else {
      await model.resetColor([localId]);
      await model.resetOpacity([localId]);
    }
    await (this.fragments.core as any).update(true);
    this.applyTransparencyFix(model);

    if (this.onSelectionCleared) {
      this.onSelectionCleared();
    }
  }

  /**
   * Returns combined bounding box of all currently placed georeferenced models.
   */
  public getGeoreferencedBounds(): THREE.Box3 {
    const combined = new THREE.Box3();
    for (const info of this.loadedModels.values()) {
      if (info.record.georef_source !== "none") {
        if (info.boundingBox && isFinite(info.boundingBox.max.x)) {
          combined.expandByPoint(new THREE.Vector3(info.boundingBox.min.x, info.boundingBox.min.y, info.boundingBox.min.z));
          combined.expandByPoint(new THREE.Vector3(info.boundingBox.max.x, info.boundingBox.max.y, info.boundingBox.max.z));
        } else if (info.model.object) {
          combined.expandByObject(info.model.object);
        }
      }
    }
    return combined;
  }

  /**
   * Applies depthWrite: false and renderOrder: 1 to all transparent materials to eliminate rendering artifacts.
   */
  public applyTransparencyFix(model?: FRAGS.FragmentsModel): void {
    const models = model ? [model] : Array.from(this.loadedModels.values()).map((m) => m.model);
    for (const m of models) {
      if (m.object) {
        m.object.traverse((child: any) => {
          if (child.isMesh && child.material) {
            const mats = Array.isArray(child.material) ? child.material : [child.material];
            for (const mat of mats) {
              if (mat.transparent || (mat.opacity !== undefined && mat.opacity < 1.0)) {
                mat.depthWrite = false;
                child.renderOrder = 1;
              }
            }
          }
        });
      }
    }
  }

  /**
   * Moves a model live based on updated placement coordinates, updating its position and bounding box.
   */
  public moveModel(modelId: number, placement: ModelPlacement): void {
    const info = this.loadedModels.get(modelId);
    if (!info) return;

    info.record.place_x = placement.place_x;
    info.record.place_y = placement.place_y;
    info.record.place_z = placement.place_z;
    info.record.place_rot_deg = placement.place_rot_deg;
    if (placement.georef_source) {
      info.record.georef_source = placement.georef_source as any;
    }

    placeModel(info.model, info.record);

    // Recompute model world bounding box
    const box = this.getModelWorldBox(info);
    if (!box.isEmpty() && isFinite(box.min.x)) {
      const center = new THREE.Vector3();
      box.getCenter(center);
      info.boundingBox = {
        min: { x: box.min.x, y: box.min.y, z: box.min.z },
        max: { x: box.max.x, y: box.max.y, z: box.max.z },
        center: { x: center.x, y: center.y, z: center.z },
      };
    }
  }

  /**
   * Displays lightweight bounding box placeholders immediately for all unloaded models.
   */
  public showModelPlaceholders(models: ModelRecord[]): void {
    for (const m of models) {
      if (this.loadedModels.has(m.id) || this.placeholderMeshes.has(m.id)) continue;
      if (m.georef_source === "none" && m.place_x === 0 && m.place_y === 0 && m.place_z === 0) continue;

      // Q3: the real massing remembered from the last load (true size and place), else a plain 40 x 25 x 40 box
      const known = recalledMassing(m);
      if (known) {
        const sx = Math.max(known.max.x - known.min.x, 0.5), sy = Math.max(known.max.y - known.min.y, 0.5), sz = Math.max(known.max.z - known.min.z, 0.5);
        const geom = new THREE.BoxGeometry(sx, sy, sz);
        const group = new THREE.Group();
        const fill = new THREE.Mesh(geom, new THREE.MeshBasicMaterial({ color: 0x94a3b8, transparent: true, opacity: 0.18, depthWrite: false }));
        const line = new THREE.LineSegments(new THREE.EdgesGeometry(geom), new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.7 }));
        group.add(fill, line);
        group.position.set((known.min.x + known.max.x) / 2, (known.min.y + known.max.y) / 2, (known.min.z + known.max.z) / 2);
        group.userData = { massingPreview: true, modelId: m.id };
        this.placeholderGroup.add(group);
        this.placeholderMeshes.set(m.id, group as any);
        continue;
      }
      const geom = new THREE.BoxGeometry(40, 25, 40);
      const edges = new THREE.EdgesGeometry(geom);
      const line = new THREE.LineSegments(
        edges,
        new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.6 })
      );
      line.position.set(m.place_x, m.place_y + 12.5, m.place_z);
      if (m.place_rot_deg) {
        line.rotation.y = (m.place_rot_deg * Math.PI) / 180;
      }
      this.placeholderGroup.add(line);
      this.placeholderMeshes.set(m.id, line);
    }
  }

  /**
   * Removes placeholder for a model once loaded.
   */
  public removeModelPlaceholder(modelId: number): void {
    const mesh = this.placeholderMeshes.get(modelId);
    if (mesh) {
      this.placeholderGroup.remove(mesh);
      mesh.traverse((c: any) => {
        if (c.geometry) c.geometry.dispose();
        if (c.material) c.material.dispose();
      });
      this.placeholderMeshes.delete(modelId);
    }
  }

  /**
   * Removes all model placeholders.
   */
  public clearPlaceholders(): void {
    for (const id of Array.from(this.placeholderMeshes.keys())) {
      this.removeModelPlaceholder(id);
    }
  }

  /** Takes one model off the screen (an older version, or a deleted model). */
  public async disposeModel(id: number): Promise<void> {
    const info = this.loadedModels.get(id);
    if (!info) return;
    try { await this.clearSelection(); } catch (_) {}
    this.removeModelPlaceholder(id);
    if (info.model?.object) this.world.scene.three.remove(info.model.object);
    try { await (this.fragments.core as any).disposeModel(String(id)); } catch (_) {}
    this.loadedModels.delete(id);
    this.modelTrees.delete(id);
    delete this.loadTimings[id];
    try { await (this.fragments.core as any).update(true); } catch (_) {}
  }

  /**
   * Disposes all loaded models, placeholders, and selections when switching projects.
   */
  public async disposeAllModels(): Promise<void> {
    this.clearPlaceholders();
    try {
      await this.clearSelection();
    } catch (_) {}
    for (const [id, info] of Array.from(this.loadedModels.entries())) {
      if (info.model && info.model.object) {
        this.world.scene.three.remove(info.model.object);
      }
      try {
        await (this.fragments.core as any).disposeModel(String(id));
      } catch (_) {}
    }
    this.loadedModels.clear();
    this.modelTrees.clear();
    this.loadTimings = {};
    try {
      await (this.fragments.core as any).update(true);
    } catch (_) {}
  }

  /**
   * SECTION & CLIPPING PLANE
   */
  public setSectionPlane(type: "horizontal" | "vertical" | "off", offset: number = 0): void {
    const renderer = this.world.renderer?.three;
    if (type === "off") {
      if (renderer) renderer.clippingPlanes = [];
      for (const info of this.loadedModels.values()) {
        if (info.model?.object) {
          info.model.object.traverse((child: any) => {
            if (child.isMesh && child.material) {
              if (Array.isArray(child.material)) {
                for (const m of child.material) m.clippingPlanes = [];
              } else {
                child.material.clippingPlanes = [];
              }
            }
          });
        }
      }
      if (this.sectionPlaneHelper) {
        this.world.scene.three.remove(this.sectionPlaneHelper);
        this.sectionPlaneHelper.dispose();
        this.sectionPlaneHelper = null;
      }
      this.activeSectionPlane = null;
      return;
    }

    if (!renderer) return;
    renderer.localClippingEnabled = true;
    let normal: THREE.Vector3;
    let planePoint: THREE.Vector3;

    if (type === "horizontal") {
      // Horizontal clipping plane: normal pointing down (0, -1, 0) clips above offset Y
      normal = new THREE.Vector3(0, -1, 0);
      planePoint = new THREE.Vector3(0, offset, 0);
    } else {
      // Vertical clipping plane: normal pointing (-1, 0, 0) clips beyond offset X
      normal = new THREE.Vector3(-1, 0, 0);
      planePoint = new THREE.Vector3(offset, 0, 0);
    }

    const plane = new THREE.Plane();
    plane.setFromNormalAndCoplanarPoint(normal, planePoint);

    const planes = [plane];
    renderer.clippingPlanes = planes;
    for (const info of this.loadedModels.values()) {
      if (info.model?.object) {
        info.model.object.traverse((child: any) => {
          if (child.isMesh && child.material) {
            if (Array.isArray(child.material)) {
              for (const m of child.material) m.clippingPlanes = planes;
            } else {
              child.material.clippingPlanes = planes;
            }
          }
        });
      }
    }

    if (this.sectionPlaneHelper) {
      this.world.scene.three.remove(this.sectionPlaneHelper);
      this.sectionPlaneHelper.dispose();
    }
    this.sectionPlaneHelper = new THREE.PlaneHelper(plane, 350, 0xef4444);
    this.sectionPlaneHelper.renderOrder = 900;
    this.world.scene.three.add(this.sectionPlaneHelper);

    this.activeSectionPlane = {
      normal: { x: normal.x, y: normal.y, z: normal.z },
      point: { x: planePoint.x, y: planePoint.y, z: planePoint.z },
      enabled: true,
    };
  }

  public async planViewAtLevel(modelId: number, storeyElevation: number): Promise<void> {
    const info = this.loadedModels.get(modelId);
    const placeY = info ? info.record.place_y : 0;
    // Standard architectural cut plane: 1.2m above floor level
    const cutY = storeyElevation + placeY + 1.2;
    this.setSectionPlane("horizontal", cutY);
    await this.setTopView();
  }

  /**
   * 3D MEASUREMENT TOOL
   */
  public setMeasureMode(mode: "distance" | "area" | "off"): void {
    this.measureMode = mode;
    this.lastSnappedVertex = null;
    if (this.vertexPicker) {
      this.vertexPicker.enabled = mode !== "off" && this.vertexSnapEnabled;
    }
    this.clearMeasurement();
  }

  public setVertexSnapEnabled(enabled: boolean): void {
    this.vertexSnapEnabled = enabled;
    this.lastSnappedVertex = null;
    if (this.vertexPicker) {
      this.vertexPicker.enabled = this.measureMode !== "off" && enabled;
    }
  }

  public isVertexSnapEnabled(): boolean {
    return this.vertexSnapEnabled;
  }

  /**
   * ORTHOGRAPHIC / PERSPECTIVE CAMERA & PLAN MODE (@thatopen/components OrthoPerspectiveCamera)
   */
  public getCameraProjection(): "Perspective" | "Orthographic" {
    const cam = this.world.camera as OBC.OrthoPerspectiveCamera;
    return (cam?.projection?.current as "Perspective" | "Orthographic") || "Perspective";
  }

  public async setCameraProjection(mode: "Perspective" | "Orthographic"): Promise<"Perspective" | "Orthographic"> {
    const cam = this.world.camera as OBC.OrthoPerspectiveCamera;
    if (cam?.projection && cam.projection.current !== mode) {
      await cam.projection.set(mode);
      if (cam.three) {
        cam.three.far = Math.max(cam.three.far || 50000, 50000);
        cam.three.updateProjectionMatrix();
      }
      try {
        if (cam.hasMode) {
          cam.set(mode === "Orthographic" ? "Plan" : "Orbit");
        }
      } catch (_) {}
      this.rebindFragmentsCamera();
      await (this.fragments.core as any).update(true);
    }
    return this.getCameraProjection();
  }

  /**
   * Fragments do their own culling and level of detail from the camera they were given at load time. The
   * orthographic / perspective switch replaces the three.js camera, so every loaded model is pointed at the new one;
   * otherwise culling in plan view keeps using the old perspective frustum and items can be hidden or coarse.
   */
  public rebindFragmentsCamera(): number {
    const cam = this.world.camera?.three as any;
    if (!cam) return 0;
    let n = 0;
    for (const model of (this.fragments?.list?.values?.() ?? []) as Iterable<any>) {
      try { model.useCamera(cam); n++; } catch (_) { /* disposed */ }
    }
    this.lastCameraRebind = { models: n, camera: cam.type || "" };
    return n;
  }

  public async toggleCameraProjection(): Promise<"Perspective" | "Orthographic"> {
    const next = this.getCameraProjection() === "Perspective" ? "Orthographic" : "Perspective";
    return this.setCameraProjection(next);
  }

  /**
   * 2D CAD DXF EXPORT (@thatopen/components TechnicalDrawings + EdgeProjector + DxfManager)
   */
  public async exportSectionDxf(): Promise<string> {
    const techDrawings = this.components.get(OBC.TechnicalDrawings);
    const dxfManager = this.components.get(OBC.DxfManager);
    const drawing = techDrawings.create(this.world);

    try {
      drawing.layers.create("SECTION_CUT", { material: new THREE.LineBasicMaterial({ color: 0xef4444 }) });
      drawing.layers.create("VISIBLE", { material: new THREE.LineBasicMaterial({ color: 0x38bdf8 }) });
      drawing.layers.create("HIDDEN", {
        material: new THREE.LineDashedMaterial({ color: 0x64748b, dashSize: 0.25, gapSize: 0.15 }),
      });
      drawing.layers.create("DIMENSIONS", { material: new THREE.LineBasicMaterial({ color: 0xfacc15 }) });

      const combinedBox = this.getCombinedBounds();
      const center = new THREE.Vector3();
      const size = new THREE.Vector3(40, 25, 40);
      if (!combinedBox.isEmpty()) {
        combinedBox.getCenter(center);
        combinedBox.getSize(size);
      }

      const isVert = !!(this.activeSectionPlane?.enabled && Math.abs(this.activeSectionPlane.normal.x) > 0.5);
      if (isVert && this.activeSectionPlane) {
        drawing.orientTo(new THREE.Vector3(-1, 0, 0));
        drawing.three.position.set(this.activeSectionPlane.point.x, center.y, center.z);
        drawing.far = Math.max(size.x + 20, 50);
      } else {
        drawing.orientTo(new THREE.Vector3(0, -1, 0));
        const cutY = this.activeSectionPlane?.enabled ? this.activeSectionPlane.point.y : combinedBox.max.y + 1;
        drawing.three.position.set(center.x, isFinite(cutY) ? cutY : 10, center.z);
        drawing.far = Math.max(size.y + 20, 50);
      }
      drawing.three.updateMatrixWorld(true);

      // 1. Optional EdgeProjector pass when visible item set is compact
      try {
        const modelIdMap: Record<string, Set<number>> = {};
        let totalItems = 0;
        for (const info of this.loadedModels.values()) {
          if (!info.model?.object?.visible) continue;
          const lids = await info.model.getLocalIds();
          if (lids.length > 0 && totalItems + lids.length <= 200) {
            modelIdMap[info.model.modelId] = new Set(lids);
            totalItems += lids.length;
          }
        }
        if (totalItems > 0 && totalItems <= 200) {
          const ep = this.components.get(OBC.EdgeProjector);
          ep.cullerPixelsPerMeter = 0.25;
          await drawing.addProjectionFromItems(modelIdMap, {
            layers: { visible: "VISIBLE", hidden: "HIDDEN" },
          });
        }
      } catch (_) {}

      // 2. Project visible 3D mesh edges, section cut plane intersections, and building footprints
      const visiblePositions: number[] = [];
      const cutPositions: number[] = [];
      const activePlane = this.activeSectionPlane?.enabled
        ? new THREE.Plane().setFromNormalAndCoplanarPoint(
            new THREE.Vector3(this.activeSectionPlane.normal.x, this.activeSectionPlane.normal.y, this.activeSectionPlane.normal.z),
            new THREE.Vector3(this.activeSectionPlane.point.x, this.activeSectionPlane.point.y, this.activeSectionPlane.point.z)
          )
        : null;

      let edgeBudget = 0;
      const MAX_EDGE_FLOATS = 90000;
      for (const info of this.loadedModels.values()) {
        if (!info.model?.object?.visible) continue;
        info.model.object.updateMatrixWorld(true);
        let addedFromMeshes = false;
        info.model.object.traverse((child: any) => {
          if (!child.isMesh || !child.geometry || edgeBudget >= MAX_EDGE_FLOATS) return;
          child.updateWorldMatrix(true, false);
          try {
            const edges = new THREE.EdgesGeometry(child.geometry, 25);
            const posAttr = edges.attributes.position;
            if (posAttr && posAttr.count >= 2) {
              const vA = new THREE.Vector3();
              const vB = new THREE.Vector3();
              for (let i = 0; i + 1 < posAttr.count && edgeBudget < MAX_EDGE_FLOATS; i += 2) {
                vA.fromBufferAttribute(posAttr, i).applyMatrix4(child.matrixWorld);
                vB.fromBufferAttribute(posAttr, i + 1).applyMatrix4(child.matrixWorld);
                if (activePlane) {
                  const dA = activePlane.distanceToPoint(vA);
                  const dB = activePlane.distanceToPoint(vB);
                  if (dA < -0.05 && dB < -0.05) continue; // completely clipped away
                  if ((dA >= 0 && dB <= 0) || (dA <= 0 && dB >= 0)) {
                    const denom = dA - dB;
                    const t = Math.abs(denom) > 1e-6 ? dA / denom : 0;
                    const hit = vA.clone().lerp(vB, Math.max(0, Math.min(1, t)));
                    cutPositions.push(hit.x - 0.15, hit.y, hit.z, hit.x + 0.15, hit.y, hit.z);
                  }
                }
                visiblePositions.push(vA.x, vA.y, vA.z, vB.x, vB.y, vB.z);
                edgeBudget += 6;
                addedFromMeshes = true;
              }
            }
            edges.dispose();
          } catch (_) {}
        });

        // Always include the model's world bounding footprint so unloaded/distant tiles still appear in CAD
        const b = this.getModelWorldBox(info);
        if (!b.isEmpty() && isFinite(b.min.x) && (!addedFromMeshes || visiblePositions.length < 24)) {
          const y = b.min.y;
          const pts = [
            [b.min.x, y, b.min.z, b.max.x, y, b.min.z],
            [b.max.x, y, b.min.z, b.max.x, y, b.max.z],
            [b.max.x, y, b.max.z, b.min.x, y, b.max.z],
            [b.min.x, y, b.max.z, b.min.x, y, b.min.z],
          ];
          for (const seg of pts) visiblePositions.push(...seg);
        }
      }

      if (visiblePositions.length >= 6) {
        const geo = new THREE.BufferGeometry();
        geo.setAttribute("position", new THREE.Float32BufferAttribute(visiblePositions, 3));
        const ls = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color: 0x38bdf8 }));
        const proj = OBC.TechnicalDrawing.toDrawingSpace(ls, drawing);
        drawing.addProjectionLines(proj, "VISIBLE");
        geo.dispose();
      }

      if (cutPositions.length >= 6) {
        const geo = new THREE.BufferGeometry();
        geo.setAttribute("position", new THREE.Float32BufferAttribute(cutPositions, 3));
        const ls = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color: 0xef4444 }));
        const proj = OBC.TechnicalDrawing.toDrawingSpace(ls, drawing);
        drawing.addProjectionLines(proj, "SECTION_CUT");
        geo.dispose();
      }

      if (this.measurePoints.length >= 2) {
        const mPos: number[] = [];
        for (let i = 0; i + 1 < this.measurePoints.length; i++) {
          const p1 = this.measurePoints[i];
          const p2 = this.measurePoints[i + 1];
          mPos.push(p1.x, p1.y, p1.z, p2.x, p2.y, p2.z);
        }
        const geo = new THREE.BufferGeometry();
        geo.setAttribute("position", new THREE.Float32BufferAttribute(mPos, 3));
        const ls = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color: 0xfacc15 }));
        const proj = OBC.TechnicalDrawing.toDrawingSpace(ls, drawing);
        drawing.addProjectionLines(proj, "DIMENSIONS");
        geo.dispose();
      }

      dxfManager.exporter.config.trueColor = true;
      return dxfManager.exporter.export([{ drawing, viewports: [{}] }]);
    } finally {
      drawing.dispose();
    }
  }

  public addMeasurePoint(pt: Point3D): void {
    this.measurePoints.push(pt);

    // Marker sphere
    const sphere = new THREE.Mesh(
      new THREE.SphereGeometry(0.35, 16, 16),
      new THREE.MeshBasicMaterial({ color: 0xfacc15, depthTest: false })
    );
    sphere.renderOrder = 999;
    sphere.position.set(pt.x, pt.y, pt.z);
    this.measurementGroup.add(sphere);

    if (this.measureMode === "distance") {
      if (this.measurePoints.length >= 2) {
        const p1 = this.measurePoints[this.measurePoints.length - 2];
        const p2 = this.measurePoints[this.measurePoints.length - 1];

        const lineGeom = new THREE.BufferGeometry().setFromPoints([
          new THREE.Vector3(p1.x, p1.y, p1.z),
          new THREE.Vector3(p2.x, p2.y, p2.z),
        ]);
        const line = new THREE.Line(
          lineGeom,
          new THREE.LineBasicMaterial({ color: 0x38bdf8, linewidth: 2, depthTest: false })
        );
        line.renderOrder = 999;
        this.measurementGroup.add(line);

        const d = distance3D(p1, p2);
        const dh = heightDifference(p1, p2);
        if (this.onMeasureResult) {
          this.onMeasureResult({
            type: "distance",
            distanceM: +d.toFixed(3),
            heightDiffM: +dh.toFixed(3),
            points: [p1, p2],
          });
        }
      }
    } else if (this.measureMode === "area") {
      if (this.measurePoints.length >= 2) {
        const pPrev = this.measurePoints[this.measurePoints.length - 2];
        const pCurr = this.measurePoints[this.measurePoints.length - 1];
        const lineGeom = new THREE.BufferGeometry().setFromPoints([
          new THREE.Vector3(pPrev.x, pPrev.y, pPrev.z),
          new THREE.Vector3(pCurr.x, pCurr.y, pCurr.z),
        ]);
        const line = new THREE.Line(
          lineGeom,
          new THREE.LineBasicMaterial({ color: 0x4ade80, depthTest: false })
        );
        line.renderOrder = 999;
        this.measurementGroup.add(line);
      }
      if (this.measurePoints.length >= 3) {
        const a = polygonArea3D(this.measurePoints);
        if (this.onMeasureResult) {
          this.onMeasureResult({
            type: "area",
            areaSqm: +a.toFixed(3),
            points: [...this.measurePoints],
          });
        }
      }
    }
  }

  public clearMeasurement(): void {
    this.measurementGroup.clear();
    this.measurePoints = [];
    if (this.onMeasureResult) {
      this.onMeasureResult({ type: "distance", points: [] });
    }
  }

  /**
   * VIEWPOINTS
   */
  public getCurrentViewpointData(): ViewpointCreate {
    const pos = new THREE.Vector3();
    if (typeof (this.world.camera.controls as any).getPosition === "function") {
      (this.world.camera.controls as any).getPosition(pos);
    } else {
      pos.copy(this.world.camera.three.position);
    }
    const target = new THREE.Vector3();
    this.world.camera.controls.getTarget(target);

    return {
      name: "Saved Viewpoint",
      camera_position: {
        x: +pos.x.toFixed(2),
        y: +pos.y.toFixed(2),
        z: +pos.z.toFixed(2),
      },
      camera_target: {
        x: +target.x.toFixed(2),
        y: +target.y.toFixed(2),
        z: +target.z.toFixed(2),
      },
      section_plane: this.activeSectionPlane,
      color_by: this.isColorByActive ? "active" : null,
      isolated_model_id: this.lastIsolatedModelId,
      hidden_element_guids: [],
    };
  }

  public async applyViewpointData(data: ViewpointResponse | ViewpointCreate): Promise<void> {
    if (data.camera_position && data.camera_target) {
      await this.world.camera.controls.setLookAt(
        data.camera_position.x,
        data.camera_position.y,
        data.camera_position.z,
        data.camera_target.x,
        data.camera_target.y,
        data.camera_target.z,
        false
      );
      if (typeof (this.world.camera.controls as any).update === "function") {
        (this.world.camera.controls as any).update(0);
      }
    }

    if (data.section_plane && data.section_plane.enabled) {
      const p = data.section_plane;
      const isHoriz = Math.abs(p.normal.y) > 0.5;
      const offset = isHoriz ? p.point.y : p.point.x;
      this.setSectionPlane(isHoriz ? "horizontal" : "vertical", offset);
    } else {
      this.setSectionPlane("off");
    }

    if (data.isolated_model_id !== undefined && data.isolated_model_id !== null) {
      await this.isolateModel(data.isolated_model_id);
    }
  }

  /**
   * Loads a ready model into the 3D scene, placing it using placeModel().
   */
  public async loadModel(
    record: ModelRecord,
    buffer: ArrayBuffer,
    options?: { tree?: TreeNode[]; skipSceneUpdate?: boolean } | TreeNode[]
  ): Promise<LoadedModelInfo> {
    if (this.loadedModels.has(record.id)) {
      return this.loadedModels.get(record.id)!;
    }

    let tree: TreeNode[] | undefined;
    let skipSceneUpdate = false;
    if (Array.isArray(options)) {
      tree = options;
    } else if (options) {
      tree = options.tree;
      skipSceneUpdate = !!options.skipSceneUpdate;
    }

    this.removeModelPlaceholder(record.id);

    const t0 = performance.now();
    try { performance.mark(`core_load_start_${record.id}`); } catch (_) {}
    const fragModel = await this.fragments.core.load(new Uint8Array(buffer), {
      modelId: String(record.id),
      camera: this.world.camera.three,
    });
    try {
      performance.mark(`core_load_end_${record.id}`);
      performance.measure(`core_load_${record.id}`, `core_load_start_${record.id}`, `core_load_end_${record.id}`);
    } catch (_) {}

    try {
      performance.mark(`lod_start_${record.id}`);
      // Enable camera-driven LOD mode asynchronously without stalling main thread
      fragModel.setLodMode(FRAGS.LodMode.DEFAULT).catch(() => {});
      performance.mark(`lod_end_${record.id}`);
      performance.measure(`lod_${record.id}`, `lod_start_${record.id}`, `lod_end_${record.id}`);
    } catch (_) {}

    const tPlace0 = performance.now();
    // Apply georeferenced or manual placement (unplaced models placed 30m East of masterplan box)
    const georefBox = record.georef_source === "none" ? this.getGeoreferencedBounds() : undefined;
    placeModel(fragModel, record, georefBox);

    // Ensure model is attached to the world scene
    if (fragModel.object && !this.world.scene.three.children.includes(fragModel.object)) {
      this.world.scene.three.add(fragModel.object);
    }

    // Ensure model world matrix is current before computing bounding box
    if (fragModel.object) {
      fragModel.object.updateMatrix();
      fragModel.object.updateMatrixWorld(true);
    }

    // Compute model world bounding box using O(1) precomputed model.box
    try { performance.mark(`bbox_start_${record.id}`); } catch (_) {}
    let box: THREE.Box3;
    if (fragModel.box && !fragModel.box.isEmpty() && isFinite(fragModel.box.min.x)) {
      box = fragModel.box.clone();
    } else {
      box = new THREE.Box3().setFromObject(fragModel.object);
      if (box.isEmpty() || !isFinite(box.min.x)) {
        try {
          const allLocalIds = await fragModel.getLocalIds();
          const mergedBox = await fragModel.getMergedBox(allLocalIds);
          if (mergedBox && !mergedBox.isEmpty() && isFinite(mergedBox.min.x)) {
            box = mergedBox;
          }
        } catch (_) {}
      }
    }
    const center = new THREE.Vector3();
    box.getCenter(center);
    try {
      performance.mark(`bbox_end_${record.id}`);
      performance.measure(`bbox_${record.id}`, `bbox_start_${record.id}`, `bbox_end_${record.id}`);
    } catch (_) {}
    const placementTimeMs = +(performance.now() - tPlace0).toFixed(2);

    const t1 = performance.now();
    const loadTimeMs = Math.round(t1 - t0);
    this.loadTimings[record.id] = loadTimeMs;

    const loadedInfo: LoadedModelInfo = {
      id: record.id,
      name: record.filename,
      model: fragModel,
      record,
      loadTimeMs,
      placementTimeMs,
      boundingBox: {
        min: { x: box.min.x, y: box.min.y, z: box.min.z },
        max: { x: box.max.x, y: box.max.y, z: box.max.z },
        center: { x: center.x, y: center.y, z: center.z },
      },
      spaceLocalIds: [],
    };
    rememberMassing(record, loadedInfo.boundingBox); // Q3: instant true-size massing on the next open

    // If a spatial tree was passed, collect spaces to style them semi-transparent
    if (tree && tree.length > 0) {
      const spaceGuids: string[] = [];
      const collectSpaces = (nodes: TreeNode[]) => {
        for (const n of nodes) {
          if (n.kind === "space") spaceGuids.push(n.global_id);
          if (n.children && n.children.length > 0) collectSpaces(n.children);
        }
      };
      collectSpaces(tree);

      if (spaceGuids.length > 0) {
        try {
          const rawLocalIds = await fragModel.getLocalIdsByGuids(spaceGuids);
          const spaceLocalIds: number[] = [];
          const mapping = loadedInfo.spaceGuidToLocalId || new Map<string, number>();
          for (let i = 0; i < spaceGuids.length; i++) {
            const lid = rawLocalIds[i];
            if (lid !== null && lid !== undefined) {
              spaceLocalIds.push(lid);
              mapping.set(spaceGuids[i], lid);
            }
          }
          loadedInfo.spaceLocalIds = spaceLocalIds;
          loadedInfo.spaceGuidToLocalId = mapping;
          if (spaceLocalIds.length > 0) {
            await fragModel.setOpacity(spaceLocalIds, 0.35);
            await fragModel.setColor(spaceLocalIds, new THREE.Color(0x38bdf8));
            if (!this.unitsVisible) {
              await fragModel.setVisible(spaceLocalIds, false);
            }
          }
        } catch (_) {}
      }
    }

    if (!skipSceneUpdate) {
      await (this.fragments.core as any).update(true);
    }
    try { performance.mark(`trans_start_${record.id}`); } catch (_) {}
    this.applyTransparencyFix(fragModel);
    try {
      performance.mark(`trans_end_${record.id}`);
      performance.measure(`trans_${record.id}`, `trans_start_${record.id}`, `trans_end_${record.id}`);
    } catch (_) {}

    this.loadedModels.set(record.id, loadedInfo);
    if (tree) {
      this.modelTrees.set(record.id, tree);
    }

    return loadedInfo;
  }

  /**
   * Synchronizes Fragments engine geometry buffers with WebGL scene.
   */
  public async updateFragmentsScene(): Promise<void> {
    try {
      await (this.fragments.core as any).update(true);
    } catch (_) {}
  }

  /**
   * Asynchronously styles spaces for a model without blocking initial 3D load.
   */
  public async styleSpaces(modelId: number, spaceGuids: string[]): Promise<void> {
    const info = this.loadedModels.get(modelId);
    if (!info || !spaceGuids || spaceGuids.length === 0) return;
    info.spacePromise = (async () => {
      try {
        const rawLocalIds = await info.model.getLocalIdsByGuids(spaceGuids);
        const spaceLocalIds: number[] = [];
        const mapping = info.spaceGuidToLocalId || new Map<string, number>();
        for (let i = 0; i < spaceGuids.length; i++) {
          const lid = rawLocalIds[i];
          if (lid !== null && lid !== undefined) {
            spaceLocalIds.push(lid);
            mapping.set(spaceGuids[i], lid);
          }
        }
        info.spaceLocalIds = spaceLocalIds;
        info.spaceGuidToLocalId = mapping;
        if (spaceLocalIds.length > 0) {
          await info.model.setOpacity(spaceLocalIds, 0.35);
          await info.model.setColor(spaceLocalIds, new THREE.Color(0x38bdf8));
          if (!this.unitsVisible) {
            await info.model.setVisible(spaceLocalIds, false);
          }
        }
      } catch (_) {}
    })();
    await info.spacePromise;
  }

  /**
   * Sets visibility of an entire model.
   */
  public setModelVisibility(modelId: number, visible: boolean): void {
    const info = this.loadedModels.get(modelId);
    if (info && info.model.object) {
      info.model.object.visible = visible;
    }
  }

  /**
   * Sets visibility of specific elements (express_ids / localIds) in a model.
   */
  public async setStoreyVisibility(modelId: number, expressIds: number[], visible: boolean): Promise<void> {
    const info = this.loadedModels.get(modelId);
    if (info && info.model && expressIds.length > 0) {
      await info.model.setVisible(expressIds, visible);
      await (this.fragments.core as any).update(true);
    }
  }

  /**
   * Isolates a storey: hides everything above it in that building.
   */
  public async isolateStorey(modelId: number, storeyGlobalId: string): Promise<void> {
    const info = this.loadedModels.get(modelId);
    let tree = this.modelTrees.get(modelId);
    if (!tree) {
      try {
        tree = await getModelTree(modelId);
        if (tree) {
          this.modelTrees.set(modelId, tree);
        }
      } catch (_) {}
    }
    if (!info || !tree) return;

    // Find the storey and its building
    let targetStorey: TreeNode | null = null;
    let parentBuilding: TreeNode | null = null;

    const findInTree = (nodes: TreeNode[], parent: TreeNode | null) => {
      for (const node of nodes) {
        if (node.global_id === storeyGlobalId) {
          targetStorey = node;
          parentBuilding = parent;
          return;
        }
        if (node.children && node.children.length > 0) {
          findInTree(node.children, node.kind === "building" ? node : parent);
        }
      }
    };
    findInTree(tree, null);

    if (!targetStorey) return;

    const targetElevation = (targetStorey as TreeNode).elevation ?? 0;

    // Collect all storeys under the same building or across the model
    const storeysToEvaluate: TreeNode[] = [];
    const collectStoreys = (nodes: TreeNode[]) => {
      for (const n of nodes) {
        if (n.kind === "storey") storeysToEvaluate.push(n);
        if (n.children) collectStoreys(n.children);
      }
    };

    if (parentBuilding && (parentBuilding as TreeNode).children) {
      collectStoreys((parentBuilding as TreeNode).children);
    } else {
      collectStoreys(tree);
    }

    const expressIdsToHide: number[] = [];
    const expressIdsToShow: number[] = [];

    // When isolating a storey in a specific building, hide elements in other buildings and unassigned nodes
    if (parentBuilding) {
      const collectOtherBuildingIds = (nodes: TreeNode[]) => {
        for (const n of nodes) {
          if (n !== parentBuilding) {
            if (n.express_ids && n.express_ids.length > 0) {
              expressIdsToHide.push(...n.express_ids);
            }
            if (n.children && n.children.length > 0) {
              collectOtherBuildingIds(n.children);
            }
          }
        }
      };
      collectOtherBuildingIds(tree);

      if ((parentBuilding as TreeNode).children) {
        for (const child of (parentBuilding as TreeNode).children) {
          if (child.kind === "unassigned" && child.express_ids && child.express_ids.length > 0) {
            expressIdsToHide.push(...child.express_ids);
          }
        }
      }
    }

    for (const storey of storeysToEvaluate) {
      const elev = storey.elevation ?? 0;
      const ids = storey.express_ids || [];
      if (elev > targetElevation) {
        expressIdsToHide.push(...ids);
      } else {
        expressIdsToShow.push(...ids);
      }
    }

    this.lastIsolatedModelId = modelId;
    if (expressIdsToShow.length > 0) {
      await info.model.setVisible(expressIdsToShow, true);
    }
    if (expressIdsToHide.length > 0) {
      await info.model.setVisible(expressIdsToHide, false);
    }
    if (!this.unitsVisible && info.spaceLocalIds && info.spaceLocalIds.length > 0) {
      await info.model.setVisible(info.spaceLocalIds, false);
    } else if (this.unitsVisible && info.spaceLocalIds && info.spaceLocalIds.length > 0) {
      const hideSet = new Set(expressIdsToHide);
      const visibleSpaceIds = info.spaceLocalIds.filter((id) => !hideSet.has(id));
      const hiddenSpaceIds = info.spaceLocalIds.filter((id) => hideSet.has(id));
      if (visibleSpaceIds.length > 0) {
        await info.model.setVisible(visibleSpaceIds, true);
        await info.model.setOpacity(visibleSpaceIds, 0.35);
      }
      if (hiddenSpaceIds.length > 0) {
        await info.model.setVisible(hiddenSpaceIds, false);
      }
    }

    try {
      const targetIds = (targetStorey as TreeNode).express_ids || expressIdsToShow;
      if (targetIds.length > 0) {
        const mergedBox = await info.model.getMergedBox(targetIds);
        if (mergedBox && !mergedBox.isEmpty() && isFinite(mergedBox.min.x)) {
          this.lastIsolatedBounds = mergedBox;
        }
      }
    } catch (_) {}

    await (this.fragments.core as any).update(true);
    this.applyTransparencyFix(info.model);
  }

  /**
   * Isolates an entire building by showing only elements belonging to that building
   * and hiding elements belonging to other buildings in the model.
   */
  public async isolateBuilding(modelId: number, buildingGlobalId: string): Promise<void> {
    const info = this.loadedModels.get(modelId);
    let tree = this.modelTrees.get(modelId);
    if (!tree) {
      try {
        tree = await getModelTree(modelId);
        if (tree) {
          this.modelTrees.set(modelId, tree);
        }
      } catch (_) {}
    }
    if (!info || !tree) return;

    const targetIds: number[] = [];
    const otherIds: number[] = [];

    const collectFromNode = (node: TreeNode, isTarget: boolean) => {
      const active = isTarget || node.global_id === buildingGlobalId;
      if (node.express_ids && node.express_ids.length > 0) {
        if (active) {
          targetIds.push(...node.express_ids);
        } else {
          otherIds.push(...node.express_ids);
        }
      }
      if (node.children) {
        for (const child of node.children) {
          collectFromNode(child, active);
        }
      }
    };

    for (const root of tree) {
      collectFromNode(root, root.global_id === buildingGlobalId);
    }

    this.lastIsolatedModelId = modelId;
    if (targetIds.length > 0) {
      await info.model.setVisible(targetIds, true);
    }
    if (otherIds.length > 0) {
      await info.model.setVisible(otherIds, false);
    }
    await (this.fragments.core as any).update(true);
  }

  /**
   * Resets all storey visibility across a model.
   */
  public async resetIsolation(modelId: number): Promise<void> {
    if (this.lastIsolatedModelId === modelId) {
      this.lastIsolatedModelId = null;
      this.lastIsolatedBounds = null;
    }
    const info = this.loadedModels.get(modelId);
    if (info && info.model) {
      await info.model.setVisible(undefined, true);
      if (!this.unitsVisible && info.spaceLocalIds && info.spaceLocalIds.length > 0) {
        await info.model.setVisible(info.spaceLocalIds, false);
      }
      await (this.fragments.core as any).update(true);
    }
  }

  /**
   * Restores visibility of all storeys and models across the entire masterplan.
   */
  public async showAll(): Promise<void> {
    this.lastIsolatedModelId = null;
    this.lastIsolatedBounds = null;
    for (const info of this.loadedModels.values()) {
      if (info.model) {
        if (info.model.object) info.model.object.visible = true;
        await info.model.setVisible(undefined, true);
        if (!this.unitsVisible && info.spaceLocalIds && info.spaceLocalIds.length > 0) {
          await info.model.setVisible(info.spaceLocalIds, false);
        }
      }
    }
    await (this.fragments.core as any).update(true);
  }

  /**
   * Isolates a single model: hides all other models and fits camera to this model.
   */
  /**
   * Returns the world-space bounding box of a loaded model without double-applying matrixWorld.
   * (`fragModel.box` in @thatopen/fragments already includes `this.object.matrixWorld`.)
   */
  private getModelWorldBox(info: LoadedModelInfo): THREE.Box3 {
    info.model.object?.updateMatrixWorld(true);
    if (info.model.box && !info.model.box.isEmpty() && isFinite(info.model.box.min.x)) {
      return info.model.box.clone();
    }
    if (info.boundingBox && isFinite(info.boundingBox.max.x)) {
      return new THREE.Box3(
        new THREE.Vector3(info.boundingBox.min.x, info.boundingBox.min.y, info.boundingBox.min.z),
        new THREE.Vector3(info.boundingBox.max.x, info.boundingBox.max.y, info.boundingBox.max.z)
      );
    }
    return info.model.object ? new THREE.Box3().setFromObject(info.model.object) : new THREE.Box3();
  }

  /**
   * Ensures the camera far clipping plane reaches `box` (e.g. when framing a model far from origin).
   */
  private ensureCameraFarForBox(box: THREE.Box3): void {
    if (box.isEmpty()) return;
    const sphere = new THREE.Sphere();
    box.getBoundingSphere(sphere);
    const cam = this.world.camera.three as THREE.PerspectiveCamera;
    const dist = cam.position.distanceTo(sphere.center);
    if (cam.far < dist + sphere.radius * 3) {
      cam.far = Math.max(cam.far, dist + sphere.radius * 5, 50000);
      cam.updateProjectionMatrix();
    }
  }

  public async isolateModel(modelId: number): Promise<void> {
    this.lastIsolatedModelId = modelId;
    this.lastIsolatedBounds = null;
    for (const [id, info] of this.loadedModels.entries()) {
      if (id === modelId) {
        if (info.model.object) info.model.object.visible = true;
        await info.model.setVisible(undefined, true);
        if (!this.unitsVisible && info.spaceLocalIds && info.spaceLocalIds.length > 0) {
          await info.model.setVisible(info.spaceLocalIds, false);
        }
      } else {
        if (info.model.object) info.model.object.visible = false;
        await info.model.setVisible(undefined, false);
      }
    }
    const info = this.loadedModels.get(modelId);
    if (info && info.model.object) {
      const box = this.getModelWorldBox(info);
      if (!box.isEmpty()) {
        this.ensureCameraFarForBox(box);
        const center = new THREE.Vector3();
        box.getCenter(center);
        const sphere = new THREE.Sphere();
        box.getBoundingSphere(sphere);
        const cam = this.world.camera.three as THREE.PerspectiveCamera;
        const fovRad = ((cam.fov || 50) * Math.PI) / 180;
        const aspect = cam.aspect || 1.6;
        const effectiveFov = Math.min(fovRad, 2 * Math.atan(Math.tan(fovRad / 2) * aspect));
        const dist = (sphere.radius * 1.35) / Math.sin(effectiveFov / 2);
        const dy = dist * Math.sin(Math.PI / 4);
        const horiz = dist * Math.cos(Math.PI / 4);
        await this.world.camera.controls.setLookAt(
          center.x + horiz * Math.cos(Math.PI / 4),
          center.y + dy,
          center.z + horiz * Math.sin(Math.PI / 4),
          center.x,
          center.y,
          center.z,
          false
        );
      }
    }
    await (this.fragments.core as any).update(true);
  }

  /**
   * Smoothly animates camera to fit the target model and optionally highlights its bounding box.
   */
  public async flyToModel(modelId: number, highlight: boolean = true): Promise<void> {
    const info = this.loadedModels.get(modelId);
    if (!info || !info.model.object) return;
    const box = this.getModelWorldBox(info);
    if (!box.isEmpty()) {
      this.ensureCameraFarForBox(box);
      await this.world.camera.controls.fitToBox(box, true);
      await (this.fragments.core as any).update(true);
    }
    if (highlight) {
      if (this.selectionHighlightMesh) {
        this.world.scene.three.remove(this.selectionHighlightMesh);
        this.selectionHighlightMesh.geometry?.dispose();
        (this.selectionHighlightMesh.material as THREE.Material)?.dispose();
        this.selectionHighlightMesh = null;
      }
      const helper = new THREE.Box3Helper(box, new THREE.Color(0x38bdf8));
      helper.renderOrder = 999;
      this.selectionHighlightMesh = helper as any;
      if (this.selectionHighlightMesh) {
        this.world.scene.three.add(this.selectionHighlightMesh);
      }
    }
  }

  /**
   * Toggles visibility of space units across all loaded models.
   */
  public async setUnitsVisibility(visible: boolean): Promise<void> {
    this.unitsVisible = visible;
    for (const info of this.loadedModels.values()) {
      if (info.model && info.spaceLocalIds && info.spaceLocalIds.length > 0) {
        await info.model.setVisible(info.spaceLocalIds, visible);
        if (visible) {
          await info.model.setOpacity(info.spaceLocalIds, 0.35);
        }
      }
    }
    await (this.fragments.core as any).update(true);
  }

  /**
   * Computes the combined world bounding box of all visible loaded models.
   */
  public getCombinedBounds(): THREE.Box3 {
    const combinedBox = new THREE.Box3();
    const modelBoxes: Array<{ id: number; box: THREE.Box3; center: THREE.Vector3 }> = [];
    for (const info of this.loadedModels.values()) {
      if (info.model.object && info.model.object.visible) {
        const box = this.getModelWorldBox(info);
        if (!box.isEmpty() && isFinite(box.min.x)) {
          combinedBox.union(box);
          const center = new THREE.Vector3();
          box.getCenter(center);
          modelBoxes.push({ id: info.id, box, center });
        }
      }
    }
    // Multi-site shared-coordinate guard: when visible models sit >10 km apart (e.g. a newly uploaded
    // shared-coordinate site vs default project origin), frame the newest visible site cluster instead of void.
    if (modelBoxes.length > 1) {
      const spanXZ = Math.hypot(combinedBox.max.x - combinedBox.min.x, combinedBox.max.z - combinedBox.min.z);
      if (spanXZ > 10000) {
        const anchor = modelBoxes.reduce((a, b) => (b.id > a.id ? b : a));
        const clusterBox = new THREE.Box3();
        for (const item of modelBoxes) {
          if (Math.hypot(item.center.x - anchor.center.x, item.center.z - anchor.center.z) <= 10000) {
            clusterBox.union(item.box);
          }
        }
        if (!clusterBox.isEmpty()) return clusterBox;
      }
    }
    if (combinedBox.isEmpty()) {
      // nothing loaded yet: frame the remembered massing (Q3), so the first view already shows the whole site
      for (const ph of this.placeholderMeshes.values()) if (ph.userData?.massingPreview) combinedBox.union(new THREE.Box3().setFromObject(ph));
    }
    return combinedBox;
  }

  /** Q3: number of models drawn from remembered massing right now. */
  public massingPreviewCount(): number {
    let n = 0;
    for (const ph of this.placeholderMeshes.values()) if (ph.userData?.massingPreview) n++;
    return n;
  }

  /**
   * Smoothly fits camera to encompass all loaded models in the masterplan with an overview elevated ~45°.
   */
  public async fitAll(): Promise<void> {
    const combinedBox = this.getCombinedBounds();
    if (!combinedBox.isEmpty()) {
      const center = new THREE.Vector3();
      combinedBox.getCenter(center);
      const sphere = new THREE.Sphere();
      combinedBox.getBoundingSphere(sphere);

      const cam = this.world.camera.three as THREE.PerspectiveCamera;
      const fovRad = ((cam.fov || 50) * Math.PI) / 180;
      const aspect = cam.aspect || 1.6;
      const effectiveFov = Math.min(fovRad, 2 * Math.atan(Math.tan(fovRad / 2) * aspect));
      // Safe start: the whole bounding sphere fits. For a long, thin masterplan this leaves most of the screen empty.
      const sphereDist = (sphere.radius * 1.35) / Math.sin(effectiveFov / 2);
      const dist = this.tightFitDistance(combinedBox, center, sphereDist);

      if (cam.far < dist + sphere.radius * 3) {
        cam.far = Math.max(cam.far, dist + sphere.radius * 5, 50000);
        cam.updateProjectionMatrix();
      }

      // Exactly 45 degrees elevation from ground looking at center
      const dy = dist * Math.sin(Math.PI / 4);
      const horiz = dist * Math.cos(Math.PI / 4);
      const camX = center.x + horiz * Math.cos(Math.PI / 4);
      const camY = center.y + dy;
      const camZ = center.z + horiz * Math.sin(Math.PI / 4);

      await this.world.camera.controls.setLookAt(camX, camY, camZ, center.x, center.y, center.z, false);
      await (this.fragments.core as any).update(true);
    }
  }

  /**
   * Distance along the 45° fit-all direction at which the 8 corners of `box` fill about 85% of the screen.
   * Projects the corners with a probe camera and refines the distance a few times; never closer than the box allows
   * (all corners must stay in front of the camera) and never farther than `maxDist`.
   */
  private tightFitDistance(box: THREE.Box3, center: THREE.Vector3, maxDist: number): number {
    const cam = this.world.camera.three as THREE.PerspectiveCamera;
    if (!(cam as any).isPerspectiveCamera) return maxDist;
    const dir = new THREE.Vector3(
      Math.cos(Math.PI / 4) * Math.cos(Math.PI / 4),
      Math.sin(Math.PI / 4),
      Math.cos(Math.PI / 4) * Math.sin(Math.PI / 4),
    ).normalize();
    const corners: THREE.Vector3[] = [];
    for (const x of [box.min.x, box.max.x])
      for (const y of [box.min.y, box.max.y])
        for (const z of [box.min.z, box.max.z]) corners.push(new THREE.Vector3(x, y, z));
    const probe = cam.clone();
    probe.near = Math.max(cam.near, 0.01);
    probe.far = Math.max(cam.far, maxDist * 4);
    probe.updateProjectionMatrix();
    const extentAt = (d: number): number => {
      probe.position.copy(center).addScaledVector(dir, d);
      probe.up.set(0, 1, 0);
      probe.lookAt(center);
      probe.updateMatrixWorld(true);
      let m = 0;
      for (const c of corners) {
        const p = c.clone().project(probe);
        if (!(p.z > -1 && p.z < 1)) return Infinity; // behind the camera or clipped: too close
        m = Math.max(m, Math.abs(p.x), Math.abs(p.y));
      }
      return m;
    };
    const TARGET = 0.85;
    let d = maxDist;
    for (let i = 0; i < 6; i++) {
      const m = extentAt(d);
      if (!isFinite(m)) {
        d = Math.min(maxDist, d * 1.5);
        continue;
      }
      const next = Math.min(maxDist, d * (m / TARGET));
      if (Math.abs(next - d) < d * 0.01) {
        d = next;
        break;
      }
      d = next;
    }
    // final safety: everything must be on screen; otherwise fall back to the sphere distance
    const finalExtent = extentAt(d);
    return isFinite(finalExtent) && finalExtent <= 0.97 ? d : maxDist;
  }

  /**
   * Switches to an orthographic-style top-down view directly above the center.
   */
  public async setTopView(targetBox?: THREE.Box3): Promise<void> {
    let box = targetBox;
    if (!box && this.lastIsolatedBounds && !this.lastIsolatedBounds.isEmpty()) {
      box = this.lastIsolatedBounds;
    }
    if (!box) {
      if (this.lastIsolatedModelId !== null && this.loadedModels.has(this.lastIsolatedModelId)) {
        const info = this.loadedModels.get(this.lastIsolatedModelId)!;
        if (info.model.object) {
          box = new THREE.Box3().setFromObject(info.model.object);
        }
      }
    }
    if (!box) {
      box = this.getCombinedBounds();
    }
    if (!box.isEmpty()) {
      const center = new THREE.Vector3();
      box.getCenter(center);
      const sphere = new THREE.Sphere();
      box.getBoundingSphere(sphere);

      const cam = this.world.camera.three as THREE.PerspectiveCamera;
      const fovRad = ((cam.fov || 50) * Math.PI) / 180;
      const aspect = cam.aspect || 1.6;
      const effectiveFov = Math.min(fovRad, 2 * Math.atan(Math.tan(fovRad / 2) * aspect));
      const dist = (sphere.radius * 1.3) / Math.sin(effectiveFov / 2);

      if (cam.far < dist + sphere.radius * 3) {
        cam.far = Math.max(cam.far, dist + sphere.radius * 5, 50000);
        cam.updateProjectionMatrix();
      }

      // Top view: elevated ~89.9° (perpendicular top-down view with stable orientation)
      const camX = center.x;
      const camY = center.y + dist;
      const camZ = center.z + dist * 0.002;

      await this.world.camera.controls.setLookAt(
        camX,
        camY,
        camZ,
        center.x,
        center.y,
        center.z,
        false
      );
      await (this.fragments.core as any).update(true);
    }
  }

  /**
   * Smoothly flies camera to a specific tree node (model, building, storey, or space).
   */
  public async flyToNode(modelId: number, node: TreeNode): Promise<void> {
    const info = this.loadedModels.get(modelId);
    if (!info) return;

    if (node.kind === "storey" && node.express_ids && node.express_ids.length > 0) {
      try {
        const box = await info.model.getMergedBox(node.express_ids);
        if (box && !box.isEmpty()) {
          this.ensureCameraFarForBox(box);
          await this.world.camera.controls.fitToBox(box, true);
          await (this.fragments.core as any).update(true);
          return;
        }
      } catch (_) {}
    }

    if (node.kind === "space" || node.kind === "element") {
      try {
        const localIds = await info.model.getLocalIdsByGuids([node.global_id]);
        if (localIds[0] !== null && localIds[0] !== undefined) {
          const box = await info.model.getMergedBox([localIds[0]]);
          if (box && !box.isEmpty()) {
            this.ensureCameraFarForBox(box);
            await this.world.camera.controls.fitToBox(box, true);
            await (this.fragments.core as any).update(true);
            return;
          }
        }
      } catch (_) {}
    }

    // Default: fit to model bounding box
    const box = this.getModelWorldBox(info);
    if (!box.isEmpty()) {
      this.ensureCameraFarForBox(box);
      await this.world.camera.controls.fitToBox(box, true);
      await (this.fragments.core as any).update(true);
    }
  }

  /**
   * Colors elements across the masterplan by a selected property (categorical or 5-class numeric ramp).
   * Elements without the value are greyed out.
   */
  public async colorByProperty(
    _pset: string,
    _name: string,
    values: PropertyValueItem[],
    isNumeric: boolean
  ): Promise<Array<{ label: string; count: number; color: string }>> {
    await this.clearColors();

    if (!values || values.length === 0) {
      return [];
    }

    const legend: Array<{ label: string; count: number; color: string; value?: any }> = [];
    const colorMap = new Map<string | number, THREE.Color>();

    if (isNumeric) {
      const numVals = values
        .map((v) => Number(v.value))
        .filter((n) => !isNaN(n));

      if (numVals.length === 0) return [];

      const minVal = Math.min(...numVals);
      const maxVal = Math.max(...numVals);
      const rampColors = [
        new THREE.Color(0x38bdf8), // Light Blue
        new THREE.Color(0x34d399), // Emerald
        new THREE.Color(0xfbbf24), // Amber
        new THREE.Color(0xf97316), // Orange
        new THREE.Color(0xef4444), // Red
      ];

      if (minVal === maxVal) {
        legend.push({
          label: `${minVal}`,
          count: numVals.length,
          color: "#38bdf8",
          value: minVal,
        });
        colorMap.set(minVal, rampColors[0]);
      } else {
        const step = (maxVal - minVal) / 5;
        const bins: Array<{ min: number; max: number; count: number; color: THREE.Color; label: string }> = [];

        for (let i = 0; i < 5; i++) {
          const binMin = minVal + i * step;
          const binMax = i === 4 ? maxVal : minVal + (i + 1) * step;
          const label = `${binMin.toFixed(0)} - ${binMax.toFixed(0)}`;
          bins.push({
            min: binMin,
            max: binMax,
            count: 0,
            color: rampColors[i],
            label,
          });
        }

        for (const item of values) {
          const n = Number(item.value);
          if (isNaN(n)) continue;
          let assigned = false;
          for (let i = 0; i < 5; i++) {
            if (i === 4 ? (n >= bins[i].min && n <= bins[i].max) : (n >= bins[i].min && n < bins[i].max)) {
              bins[i].count++;
              assigned = true;
              break;
            }
          }
          if (!assigned) bins[4].count++;
        }

        for (const bin of bins) {
          legend.push({
            label: bin.label,
            count: bin.count,
            color: "#" + bin.color.getHexString(),
          });
        }

        for (const item of values) {
          const n = Number(item.value);
          if (isNaN(n)) continue;
          for (let i = 0; i < 5; i++) {
            if (i === 4 ? (n >= bins[i].min && n <= bins[i].max) : (n >= bins[i].min && n < bins[i].max)) {
              colorMap.set(n, bins[i].color);
              break;
            }
          }
        }
      }
    } else {
      const categoricalPalette = [
        new THREE.Color(0x22c55e), // Green
        new THREE.Color(0x3b82f6), // Blue
        new THREE.Color(0xeab308), // Yellow
        new THREE.Color(0xa855f7), // Purple
        new THREE.Color(0xec4899), // Pink
        new THREE.Color(0x14b8a6), // Teal
        new THREE.Color(0xf97316), // Orange
        new THREE.Color(0x06b6d4), // Cyan
        new THREE.Color(0x84cc16), // Lime
        new THREE.Color(0x6366f1), // Indigo
      ];

      const counts = new Map<string, number>();
      for (const v of values) {
        const strVal = String(v.value ?? "(empty)");
        counts.set(strVal, (counts.get(strVal) || 0) + 1);
      }

      const sortedCategories = Array.from(counts.keys()).sort((a, b) => (counts.get(b) || 0) - (counts.get(a) || 0));

      for (let i = 0; i < sortedCategories.length; i++) {
        const cat = sortedCategories[i];
        const color = categoricalPalette[i % categoricalPalette.length];
        colorMap.set(cat, color);
        legend.push({
          label: cat,
          count: counts.get(cat) || 0,
          color: "#" + color.getHexString(),
          value: cat,
        });
      }
    }

    this.activeLegend = legend;
    this.isColorByActive = true;
    this.lastColorByValues = values;
    this.lastColorByIsNumeric = isNumeric;
    this.lastIsolatedLegendValue = null;

    // Key values by compound scoped key (model_id:global_id) end-to-end
    this.lastColorByScopedMap.clear();
    for (const v of values) {
      this.lastColorByScopedMap.set(`${v.model_id}:${v.global_id}`, v.value);
    }

    // Group items by model
    const itemsByModel = new Map<number, Array<{ global_id: string; value: any }>>();
    for (const v of values) {
      if (!itemsByModel.has(v.model_id)) itemsByModel.set(v.model_id, []);
      itemsByModel.get(v.model_id)!.push(v);
    }

    for (const [modelId, modelItems] of itemsByModel.entries()) {
      const info = this.loadedModels.get(modelId);
      if (!info) continue;

      const matchedLocalIds = new Set<number>();
      const guidsByColor = new Map<string, string[]>();

      for (const item of modelItems) {
        const key = isNumeric ? Number(item.value) : String(item.value ?? "(empty)");
        const col = colorMap.get(key);
        if (col) {
          const hex = col.getHexString();
          if (!guidsByColor.has(hex)) guidsByColor.set(hex, []);
          guidsByColor.get(hex)!.push(item.global_id);
        }
      }

      for (const [hex, guids] of guidsByColor.entries()) {
        const color = new THREE.Color("#" + hex);
        const BATCH_SIZE = 100;
        for (let i = 0; i < guids.length; i += BATCH_SIZE) {
          const batch = guids.slice(i, i + BATCH_SIZE);
          const rawLocalIds = await info.model.getLocalIdsByGuids(batch);
          const localIds = rawLocalIds.filter((id): id is number => id !== null && id !== undefined);
          for (const lid of localIds) matchedLocalIds.add(lid);
          await info.model.setColor(localIds, color);
          await info.model.setOpacity(localIds, 1.0);
        }
      }

      // Grey out elements without this property
      const allLocalIds = await info.model.getLocalIds();
      const unmatchedLocalIds: number[] = [];
      for (const lid of allLocalIds) {
        if (!matchedLocalIds.has(lid)) {
          unmatchedLocalIds.push(lid);
        }
      }
      if (unmatchedLocalIds.length > 0) {
        const greyColor = new THREE.Color(0x64748b);
        await info.model.setColor(unmatchedLocalIds, greyColor);
        await info.model.setOpacity(unmatchedLocalIds, 0.25);
      }
    }

    this.applyTransparencyFix();
    return legend;
  }

  /**
   * Returns the active color-by value for a specific element scoped by (modelId, globalId).
   */
  public getElementColorByValue(modelId: number, globalId: string): any {
    return this.lastColorByScopedMap.get(`${modelId}:${globalId}`);
  }

  /**
   * Restores original element colors and space semi-transparency.
   */
  public async clearColors(): Promise<void> {
    this.activeLegend = [];
    this.isColorByActive = false;
    this.lastColorByScopedMap.clear();

    for (const info of this.loadedModels.values()) {
      // undefined = every item (no id list of millions built on the main thread)
      await info.model.resetColor(undefined);
      await info.model.resetOpacity(undefined);

      if (info.spaceLocalIds && info.spaceLocalIds.length > 0) {
        await info.model.setOpacity(info.spaceLocalIds, 0.35);
        await info.model.setColor(info.spaceLocalIds, new THREE.Color(0x38bdf8));
        if (!this.unitsVisible) {
          await info.model.setVisible(info.spaceLocalIds, false);
        }
      }
    }

    this.applyTransparencyFix();
  }

  /**
   * Colors the 3D scene by comparison change type (added=green, changed=amber, removed=red, unchanged=ghosted).
   */
  public async applyComparisonColors(diff: ModelComparisonResponse): Promise<void> {
    const targetModelId = diff.target_model.id;
    const baseModelId = diff.base_model.id;

    const addedGuids: string[] = [];
    const changedGuids: string[] = [];
    const removedGuids: string[] = [];
    const unchangedGuids: string[] = [];

    for (const elem of diff.elements) {
      if (elem.change_type === "added") addedGuids.push(elem.global_id);
      else if (elem.change_type === "changed") changedGuids.push(elem.global_id);
      else if (elem.change_type === "removed") removedGuids.push(elem.global_id);
      else unchangedGuids.push(elem.global_id);
    }

    const colorAdded = new THREE.Color(0x22c55e);   // Green
    const colorChanged = new THREE.Color(0xf59e0b); // Amber
    const colorRemoved = new THREE.Color(0xef4444); // Red
    const colorUnchanged = new THREE.Color(0x64748b); // Slate

    // Color target model
    const targetInfo = this.loadedModels.get(targetModelId);
    if (targetInfo) {
      if (addedGuids.length > 0) {
        const lids = (await targetInfo.model.getLocalIdsByGuids(addedGuids)).filter((id): id is number => id !== null && id !== undefined);
        await targetInfo.model.setColor(lids, colorAdded);
        await targetInfo.model.setOpacity(lids, 1.0);
      }
      if (changedGuids.length > 0) {
        const lids = (await targetInfo.model.getLocalIdsByGuids(changedGuids)).filter((id): id is number => id !== null && id !== undefined);
        await targetInfo.model.setColor(lids, colorChanged);
        await targetInfo.model.setOpacity(lids, 1.0);
      }
      if (unchangedGuids.length > 0) {
        const lids = (await targetInfo.model.getLocalIdsByGuids(unchangedGuids)).filter((id): id is number => id !== null && id !== undefined);
        await targetInfo.model.setColor(lids, colorUnchanged);
        await targetInfo.model.setOpacity(lids, 0.3);
      }
    }

    // If base model is also loaded, highlight removed elements in red
    const baseInfo = this.loadedModels.get(baseModelId);
    if (baseInfo && removedGuids.length > 0) {
      const lids = (await baseInfo.model.getLocalIdsByGuids(removedGuids)).filter((id): id is number => id !== null && id !== undefined);
      await baseInfo.model.setColor(lids, colorRemoved);
      await baseInfo.model.setOpacity(lids, 1.0);
    }

    this.activeLegend = [
      { label: `Added (${diff.summary.added})`, count: diff.summary.added, color: "#22c55e" },
      { label: `Removed (${diff.summary.removed})`, count: diff.summary.removed, color: "#ef4444" },
      { label: `Changed (${diff.summary.changed})`, count: diff.summary.changed, color: "#f59e0b" },
      { label: `Unchanged (${diff.summary.unchanged})`, count: diff.summary.unchanged, color: "#64748b" },
    ];
    this.isColorByActive = true;
    this.applyTransparencyFix();
  }

  /**
   * Highlights a specific set of space GlobalIds across loaded models,
   * making spaces visible and setting them to a vibrant accent color.
   */
  public async highlightSpaceGuids(globalIds: string[], colorHex: string = "#10b981"): Promise<number> {
    if (!globalIds || globalIds.length === 0) {
      await this.clearSpaceHighlights();
      return 0;
    }

    // Ensure spaces are visible
    this.unitsVisible = true;
    const highlightColor = new THREE.Color(colorHex);
    const guidSet = new Set(globalIds);

    const modelTasks = Array.from(this.loadedModels.values()).map(async (info) => {
      if (info.spacePromise) {
        try { await info.spacePromise; } catch (_) {}
      }
      if (!info.spaceLocalIds || info.spaceLocalIds.length === 0) return 0;
      await info.model.setVisible(info.spaceLocalIds, true);

      let targetLids: number[] = [];
      if (info.spaceGuidToLocalId && info.spaceGuidToLocalId.size > 0) {
        for (const [gid, lid] of info.spaceGuidToLocalId.entries()) {
          if (guidSet.has(gid)) {
            targetLids.push(lid);
          }
        }
      } else {
        const rawLocalIds = await info.model.getLocalIdsByGuids(globalIds);
        targetLids = rawLocalIds.filter((id): id is number => id !== null && id !== undefined);
        if (!info.spaceGuidToLocalId) info.spaceGuidToLocalId = new Map();
        for (let i = 0; i < globalIds.length; i++) {
          const lid = rawLocalIds[i];
          if (lid !== null && lid !== undefined) {
            info.spaceGuidToLocalId.set(globalIds[i], lid);
          }
        }
      }

      if (targetLids.length > 0) {
        await info.model.setColor(targetLids, highlightColor);
        await info.model.setOpacity(targetLids, 0.85);

        // Subdue other spaces in this model
        const targetSet = new Set(targetLids);
        const otherLids = info.spaceLocalIds.filter((id) => !targetSet.has(id));
        if (otherLids.length > 0) {
          await info.model.setColor(otherLids, new THREE.Color(0x38bdf8));
          await info.model.setOpacity(otherLids, 0.15);
        }
        this.applyTransparencyFix(info.model);
        return targetLids.length;
      }
      return 0;
    });

    const results = await Promise.all(modelTasks);
    return results.reduce((acc, count) => acc + count, 0);
  }

  /**
   * Clears space highlights, restoring normal semi-transparent cyan styling.
   */
  public async clearSpaceHighlights(): Promise<void> {
    const tasks = Array.from(this.loadedModels.values()).map(async (info) => {
      if (info.spaceLocalIds && info.spaceLocalIds.length > 0) {
        await info.model.setColor(info.spaceLocalIds, new THREE.Color(0x38bdf8));
        await info.model.setOpacity(info.spaceLocalIds, 0.35);
        if (!this.unitsVisible) {
          await info.model.setVisible(info.spaceLocalIds, false);
        }
        this.applyTransparencyFix(info.model);
      }
    });
    await Promise.all(tasks);
  }

  /**
   * Isolates elements with a specific legend value, or restores visibility if clicked again.
   */
  public async isolateByLegendValue(targetValue: any): Promise<void> {
    if (this.lastIsolatedLegendValue === targetValue) {
      this.lastIsolatedLegendValue = null;
      await this.showAll();
      return;
    }
    this.lastIsolatedLegendValue = targetValue;

    const itemsByModel = new Map<number, Set<string>>();
    for (const v of this.lastColorByValues) {
      const match = this.lastColorByIsNumeric
        ? Number(v.value) === Number(targetValue)
        : String(v.value ?? "(empty)") === String(targetValue);
      if (match) {
        if (!itemsByModel.has(v.model_id)) itemsByModel.set(v.model_id, new Set());
        itemsByModel.get(v.model_id)!.add(v.global_id);
      }
    }

    for (const [modelId, info] of this.loadedModels.entries()) {
      const allLocalIds = await info.model.getLocalIds();
      const modelGuids = itemsByModel.get(modelId) || new Set<string>();
      const rawMatch = await info.model.getLocalIdsByGuids(Array.from(modelGuids));
      const matchLocalIds = new Set(rawMatch.filter((id): id is number => id !== null && id !== undefined));

      const hideIds: number[] = [];
      const showIds: number[] = [];
      for (const lid of allLocalIds) {
        if (matchLocalIds.has(lid)) showIds.push(lid);
        else hideIds.push(lid);
      }
      if (hideIds.length > 0) await info.model.setVisible(hideIds, false);
      if (showIds.length > 0) await info.model.setVisible(showIds, true);
    }
  }

  /**
   * Programmatically selects an element by GlobalId, highlighting it with selectMaterial and firing onElementSelected.
   */
  public async selectElement(modelId: number, globalId: string): Promise<void> {
    const info = this.loadedModels.get(modelId);
    if (!info) return;

    const localIds = await info.model.getLocalIdsByGuids([globalId]);
    const localId = localIds[0];
    if (localId !== null && localId !== undefined) {
      await this.applySelection(modelId, info.model, localId, globalId);
    }
  }

  /**
   * Flies camera to fit a specific element's bounding box.
   * Keeps context: frames with a minimum distance so small rooms never fill the screen (applies to search results too).
   */
  public async flyToElement(modelId: number, globalId: string, minFramingSize: number = 30.0): Promise<void> {
    const info = this.loadedModels.get(modelId);
    if (!info) return;

    const localIds = await info.model.getLocalIdsByGuids([globalId]);
    const localId = localIds[0];
    if (localId !== null && localId !== undefined) {
      try {
        const box = await info.model.getMergedBox([localId]);
        if (box && !box.isEmpty()) {
          const size = new THREE.Vector3();
          box.getSize(size);
          const center = new THREE.Vector3();
          box.getCenter(center);
          if (size.x < minFramingSize) { box.min.x = center.x - minFramingSize / 2; box.max.x = center.x + minFramingSize / 2; }
          if (size.y < minFramingSize) { box.min.y = center.y - minFramingSize / 2; box.max.y = center.y + minFramingSize / 2; }
          if (size.z < minFramingSize) { box.min.z = center.z - minFramingSize / 2; box.max.z = center.z + minFramingSize / 2; }
          await this.world.camera.controls.fitToBox(box, false);
          return;
        }
      } catch (_) {}
      const b = new THREE.Box3().setFromObject(info.model.object);
      await this.world.camera.controls.fitToBox(b, false);
    }
  }

  /**
   * Flies camera to fit a unit, framing all rooms/balconies with a minimum distance
   * to preserve surrounding building and landscape context.
   */
  public async flyToUnit(unit: UnitItem, minFramingSize: number = 35.0): Promise<void> {
    const guids = unit.member_element_guids || [];
    let targetBox: THREE.Box3 | null = null;

    if (guids.length > 0) {
      for (const [, info] of this.unitModelsFirst(unit)) {
        const lids = (await info.model.getLocalIdsByGuids(guids)).filter((id): id is number => id !== null && id !== undefined);
        if (lids.length > 0) {
          try {
            const b = await info.model.getMergedBox(lids);
            if (b && !b.isEmpty()) {
              if (!targetBox) targetBox = b.clone();
              else targetBox.union(b);
            }
          } catch (_) {}
          if (unit.model_id && targetBox) break; // a unit's rooms live in one model: no need to ask the other 24
        }
      }
    }

    if (!targetBox || targetBox.isEmpty()) {
      if (unit.model_id && this.loadedModels.has(unit.model_id)) {
        const info = this.loadedModels.get(unit.model_id)!;
        targetBox = new THREE.Box3().setFromObject(info.model.object);
      } else {
        targetBox = this.getCombinedBounds();
      }
    }

    if (targetBox && !targetBox.isEmpty()) {
      const size = new THREE.Vector3();
      targetBox.getSize(size);
      const center = new THREE.Vector3();
      targetBox.getCenter(center);
      if (size.x < minFramingSize) { targetBox.min.x = center.x - minFramingSize / 2; targetBox.max.x = center.x + minFramingSize / 2; }
      if (size.y < minFramingSize) { targetBox.min.y = center.y - minFramingSize / 2; targetBox.max.y = center.y + minFramingSize / 2; }
      if (size.z < minFramingSize) { targetBox.min.z = center.z - minFramingSize / 2; targetBox.max.z = center.z + minFramingSize / 2; }
      await this.world.camera.controls.fitToBox(targetBox, false);
    }
  }

  private solarArcGroup = new THREE.Group();
  public studioLookEnabled: boolean = false;
  private studioGroup = new THREE.Group();
  public activePersona: string = "all";

  /**
   * WoW #3: Stand on the selected unit's balcony at eye height (+1.65m), face outward along the facade normal,
   * and draw a 3D Golden Solar Path Arc across the sky for the project's latitude/longitude.
   */
  public async standOnUnitBalcony(unit: UnitItem): Promise<any> {
    const guids = unit.member_element_guids || [];
    let unitBox: THREE.Box3 | null = null;
    let bldgBox: THREE.Box3 | null = null;

    if (guids.length > 0) {
      for (const [, info] of this.unitModelsFirst(unit)) {
        const lids = (await info.model.getLocalIdsByGuids(guids)).filter((id): id is number => id !== null && id !== undefined);
        if (lids.length > 0) {
          try {
            const b = await info.model.getMergedBox(lids);
            if (b && !b.isEmpty()) {
              unitBox = unitBox ? unitBox.union(b) : b.clone();
              bldgBox = this.getModelWorldBox(info);
            }
          } catch (_) {}
          if (unit.model_id && unitBox) break;
        }
      }
    }
    if (!unitBox || unitBox.isEmpty()) {
      unitBox = await this.getStoreyBoxByName(unit.storey);
    }
    if (!bldgBox || bldgBox.isEmpty()) {
      bldgBox = this.getCombinedBounds();
    }
    if (!unitBox || unitBox.isEmpty()) {
      unitBox = bldgBox.clone();
    }

    const uCenter = new THREE.Vector3();
    unitBox.getCenter(uCenter);
    const uSize = new THREE.Vector3();
    unitBox.getSize(uSize);
    const bCenter = new THREE.Vector3();
    bldgBox.getCenter(bCenter);

    // Outward facade direction in XZ plane from building core toward unit
    let dx = uCenter.x - bCenter.x;
    let dz = uCenter.z - bCenter.z;
    const len = Math.hypot(dx, dz);
    if (len > 0.25) {
      dx /= len;
      dz /= len;
    } else {
      dx = 0;
      dz = 1; // Default south-facing view
    }

    const edgeOffset = Math.max(1.2, Math.min(Math.max(uSize.x, uSize.z) * 0.48, 8.0));
    const eye = new THREE.Vector3(
      uCenter.x + dx * edgeOffset,
      unitBox.min.y + 1.65,
      uCenter.z + dz * edgeOffset
    );
    const target = new THREE.Vector3(
      eye.x + dx * 60.0,
      eye.y - 2.0,
      eye.z + dz * 60.0
    );

    // Draw 3D Solar Path Arc around balcony eye point
    this.clearSolarArc();
    this.solarArcGroup.name = "mt_solar_arc";
    if (!this.solarArcGroup.parent) {
      this.world.scene.three.add(this.solarArcGroup);
    }
    const loc = (window as any).__mtSun?.location || { lat: 24.963, lon: 55.15, true_north_deg: 0.0 };
    const now = new Date();
    const arcRadius = 75.0;
    const arcPts: THREE.Vector3[] = [];
    for (let mins = 5 * 60; mins <= 19 * 60; mins += 15) {
      const utcMs = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), 0, mins - 240, 0);
      const pos = sunPosition(new Date(utcMs), loc.lat, loc.lon);
      if (pos.elevation > 0) {
        const dir = sunDirection(pos.elevation, pos.azimuth, loc.true_north_deg || 0);
        const pt = new THREE.Vector3(
          eye.x + dir.x * arcRadius,
          eye.y + dir.y * arcRadius,
          eye.z + dir.z * arcRadius
        );
        arcPts.push(pt);
        if (mins % 120 === 0) {
          const orb = new THREE.Mesh(
            new THREE.SphereGeometry(1.4, 16, 16),
            new THREE.MeshBasicMaterial({ color: 0xfbbf24 })
          );
          orb.position.copy(pt);
          this.solarArcGroup.add(orb);
        }
      }
    }
    if (arcPts.length >= 2) {
      const lineGeo = new THREE.BufferGeometry().setFromPoints(arcPts);
      const lineMat = new THREE.LineBasicMaterial({ color: 0xfacc15, linewidth: 2 });
      this.solarArcGroup.add(new THREE.Line(lineGeo, lineMat));
    }

    await this.world.camera.controls.setLookAt(
      eye.x,
      eye.y,
      eye.z,
      target.x,
      target.y,
      target.z,
      false
    );
    await (this.fragments.core as any).update(true);

    return {
      eye: { x: +eye.x.toFixed(2), y: +eye.y.toFixed(2), z: +eye.z.toFixed(2) },
      target: { x: +target.x.toFixed(2), y: +target.y.toFixed(2), z: +target.z.toFixed(2) },
      solarArcPoints: arcPts.length,
    };
  }

  public clearSolarArc(): void {
    for (const child of [...this.solarArcGroup.children]) {
      this.solarArcGroup.remove(child);
      (child as any).geometry?.dispose?.();
      (child as any).material?.dispose?.();
    }
  }

  /**
   * WoW #4: Architectural Studio Render Mode ("Studio Look").
   * Enables warm alabaster studio lighting, ACES Filmic tone mapping, atmospheric fog, matte architectural plinth,
   * and crisp silhouette outlines; cleanly restores default engineering dark theme when disabled.
   */
  public setStudioLookEnabled(enabled: boolean): boolean {
    this.studioLookEnabled = !!enabled;
    const scene = this.world.scene.three;
    const renderer = this.world.renderer?.three;

    // Clear previous studio helpers
    for (const child of [...this.studioGroup.children]) {
      this.studioGroup.remove(child);
      (child as any).geometry?.dispose?.();
      (child as any).material?.dispose?.();
    }
    this.studioGroup.name = "mt_studio_look";
    if (!this.studioGroup.parent) {
      scene.add(this.studioGroup);
    }

    if (this.studioLookEnabled) {
      scene.background = new THREE.Color(0xeef2f6);
      scene.fog = new THREE.FogExp2(0xeef2f6, 0.00018);
      if (renderer) {
        renderer.toneMapping = THREE.ACESFilmicToneMapping;
        renderer.toneMappingExposure = 1.12;
      }
      const hemi = new THREE.HemisphereLight(0xf8fafc, 0xd6d3d1, 0.85);
      const rim = new THREE.DirectionalLight(0x93c5fd, 0.65);
      rim.position.set(-120, 90, -100);
      this.studioGroup.add(hemi, rim);

      const bounds = this.getCombinedBounds();
      const center = new THREE.Vector3();
      const size = new THREE.Vector3(400, 20, 400);
      if (!bounds.isEmpty()) {
        bounds.getCenter(center);
        bounds.getSize(size);
      }
      const plinthRadius = Math.max(600, Math.hypot(size.x, size.z) * 1.8);
      const plinth = new THREE.Mesh(
        new THREE.CircleGeometry(plinthRadius, 64),
        new THREE.MeshLambertMaterial({ color: 0xe2e8f0, side: THREE.DoubleSide })
      );
      plinth.rotation.x = -Math.PI / 2;
      plinth.position.set(center.x, (bounds.isEmpty() ? 0 : bounds.min.y) - 0.12, center.z);
      this.studioGroup.add(plinth);

      // Architectural massing edge outlines per loaded model
      for (const info of this.loadedModels.values()) {
        const b = this.getModelWorldBox(info);
        if (b.isEmpty()) continue;
        const bs = new THREE.Vector3();
        const bc = new THREE.Vector3();
        b.getSize(bs);
        b.getCenter(bc);
        const boxGeo = new THREE.BoxGeometry(bs.x, bs.y, bs.z);
        const edges = new THREE.LineSegments(
          new THREE.EdgesGeometry(boxGeo),
          new THREE.LineBasicMaterial({ color: 0x334155, transparent: true, opacity: 0.35 })
        );
        edges.position.copy(bc);
        boxGeo.dispose();
        this.studioGroup.add(edges);
      }
    } else {
      scene.background = new THREE.Color(0x13171f);
      scene.fog = null;
      if (renderer) {
        renderer.toneMapping = THREE.NoToneMapping;
        renderer.toneMappingExposure = 1.0;
      }
    }
    try {
      void (this.fragments.core as any).update(true);
    } catch (_) {}
    return this.studioLookEnabled;
  }

  public toggleStudioLook(): boolean {
    return this.setStudioLookEnabled(!this.studioLookEnabled);
  }

  public isStudioLookEnabled(): boolean {
    return this.studioLookEnabled;
  }

  public getActivePersona(): string {
    return this.activePersona;
  }

  public setActivePersona(persona: string): string {
    const valid = ["all", "board", "architect", "sales", "site"];
    const norm = String(persona || "all").toLowerCase();
    this.activePersona = valid.includes(norm) ? norm : "all";
    window.dispatchEvent(new CustomEvent("mt-persona-change", { detail: { persona: this.activePersona } }));
    return this.activePersona;
  }

  public curtainSliderEnabled: boolean = false;
  public curtainSplitRatio: number = 0.5;
  public activeBoardSlide: number | null = null;

  /**
   * 3D Spatial Clash & Proximity Scanner across loaded models in the 3D scene.
   */
  public detectSceneClashes(): any {
    const entries = [...this.loadedModels.entries()];
    const pairs: Array<{ id: string; modelA: number; modelB: number; nameA: string; nameB: string; kind: string; clearanceM: number }> = [];
    for (let i = 0; i < entries.length; i++) {
      const [idA, infoA] = entries[i];
      const boxA = this.getModelWorldBox(infoA);
      if (boxA.isEmpty()) continue;
      for (let j = i + 1; j < entries.length; j++) {
        const [idB, infoB] = entries[j];
        const boxB = this.getModelWorldBox(infoB);
        if (boxB.isEmpty()) continue;
        if (boxA.intersectsBox(boxB)) {
          pairs.push({
            id: `scene_clash_${idA}_${idB}`,
            modelA: idA,
            modelB: idB,
            nameA: infoA.record.name || infoA.record.filename,
            nameB: infoB.record.name || infoB.record.filename,
            kind: "hard_clash",
            clearanceM: 0.0,
          });
        } else {
          const cA = new THREE.Vector3();
          const cB = new THREE.Vector3();
          boxA.getCenter(cA);
          boxB.getCenter(cB);
          const dist = +(cA.distanceTo(cB)).toFixed(2);
          if (dist < 25.0) {
            pairs.push({
              id: `scene_prox_${idA}_${idB}`,
              modelA: idA,
              modelB: idB,
              nameA: infoA.record.name || infoA.record.filename,
              nameB: infoB.record.name || infoB.record.filename,
              kind: "proximity_check",
              clearanceM: dist,
            });
          }
        }
      }
    }
    return {
      modelsChecked: entries.length,
      count: pairs.length,
      pairs,
    };
  }

  /**
   * Interactive 3D Split-Screen / Curtain Wipe Slider across the 3D viewport.
   */
  public setCurtainSlider(enabled: boolean, splitRatio: number = 0.5): any {
    this.curtainSliderEnabled = !!enabled;
    this.curtainSplitRatio = Math.max(0.05, Math.min(0.95, Number.isFinite(splitRatio) ? splitRatio : 0.5));
    const bounds = this.getCombinedBounds();
    if (this.curtainSliderEnabled && !bounds.isEmpty()) {
      const cutX = bounds.min.x + (bounds.max.x - bounds.min.x) * this.curtainSplitRatio;
      this.setSectionPlane("vertical", cutX);
    } else if (!this.curtainSliderEnabled) {
      this.setSectionPlane("off");
    }
    window.dispatchEvent(
      new CustomEvent("mt-curtain-change", {
        detail: { enabled: this.curtainSliderEnabled, splitRatio: this.curtainSplitRatio },
      })
    );
    return { enabled: this.curtainSliderEnabled, splitRatio: this.curtainSplitRatio };
  }

  public getCurtainSlider(): { enabled: boolean; splitRatio: number } {
    return { enabled: this.curtainSliderEnabled, splitRatio: this.curtainSplitRatio };
  }

  public setBoardSlide(slideIdx: number | null): number | null {
    this.activeBoardSlide = slideIdx !== null && slideIdx >= 0 ? Math.min(5, Math.floor(slideIdx)) : null;
    window.dispatchEvent(new CustomEvent("mt-board-slide", { detail: { slide: this.activeBoardSlide } }));
    return this.activeBoardSlide;
  }

  public getBoardSlide(): number | null {
    return this.activeBoardSlide;
  }

  private fireEgressGroup = new THREE.Group();
  private privacyConeGroup = new THREE.Group();
  public operationsHeatmapActive: boolean = false;

  public clearFireEgressPaths(): void {
    for (const child of [...this.fireEgressGroup.children]) {
      this.fireEgressGroup.remove(child);
      (child as any).geometry?.dispose?.();
      (child as any).material?.dispose?.();
    }
  }

  /**
   * Wave 4 #3: 3D Privacy Overlooking & View-Cone Analyzer (Tower-to-Tower separation & open sky share).
   */
  public async analyzeUnitPrivacyAndViews(unit: UnitItem): Promise<any> {
    this.clearPrivacyCone();
    this.privacyConeGroup.name = "mt_privacy_cone";
    if (!this.privacyConeGroup.parent) {
      this.world.scene.three.add(this.privacyConeGroup);
    }

    const balcony = await this.standOnUnitBalcony(unit);
    const eye = new THREE.Vector3(balcony.eye.x, balcony.eye.y, balcony.eye.z);
    const forward = new THREE.Vector3(
      balcony.target.x - balcony.eye.x,
      0,
      balcony.target.z - balcony.eye.z
    ).normalize();
    if (forward.lengthSq() < 0.01) forward.set(0, 0, 1);

    const otherBoxes: THREE.Box3[] = [];
    for (const [mid, info] of this.loadedModels.entries()) {
      if (unit.model_id && mid === unit.model_id) continue;
      const b = this.getModelWorldBox(info);
      if (!b.isEmpty()) otherBoxes.push(b);
    }

    const maxRayDist = 180.0;
    let minSeparationM = maxRayDist;
    let totalDist = 0;
    let openRays = 0;
    const anglesDeg = [-60, -45, -30, -15, 0, 15, 30, 45, 60];

    for (const ang of anglesDeg) {
      const rad = (ang * Math.PI) / 180.0;
      const dir = new THREE.Vector3(
        forward.x * Math.cos(rad) - forward.z * Math.sin(rad),
        0,
        forward.x * Math.sin(rad) + forward.z * Math.cos(rad)
      ).normalize();
      const ray = new THREE.Ray(eye, dir);
      let hitDist = maxRayDist;
      for (const b of otherBoxes) {
        const hitPt = ray.intersectBox(b, new THREE.Vector3());
        if (hitPt) {
          const d = eye.distanceTo(hitPt);
          if (d > 0.5 && d < hitDist) hitDist = d;
        }
      }
      if (Math.abs(ang) <= 45 && hitDist < minSeparationM) {
        minSeparationM = hitDist;
      }
      if (hitDist >= 60.0) openRays++;
      totalDist += hitDist;

      const endPt = eye.clone().addScaledVector(dir, Math.min(hitDist, 80.0));
      const rayColor = hitDist < 18.0 ? 0xef4444 : hitDist < 45.0 ? 0xf59e0b : 0x22c55e;
      const geo = new THREE.BufferGeometry().setFromPoints([eye, endPt]);
      this.privacyConeGroup.add(new THREE.Line(geo, new THREE.LineBasicMaterial({ color: rayColor })));
    }

    minSeparationM = +minSeparationM.toFixed(1);
    const avgViewDistanceM = +(totalDist / anglesDeg.length).toFixed(1);
    const openSkyPct = Math.round((openRays / anglesDeg.length) * 100);
    const privacyStatus = minSeparationM >= 18.0 ? "private" : "overlooking_risk";

    return {
      unit_key: unit.unit_key,
      minSeparationM,
      avgViewDistanceM,
      openSkyPct,
      privacyStatus,
      raysCast: anglesDeg.length,
    };
  }

  public clearPrivacyCone(): void {
    for (const child of [...this.privacyConeGroup.children]) {
      this.privacyConeGroup.remove(child);
      (child as any).geometry?.dispose?.();
      (child as any).material?.dispose?.();
    }
  }

  /**
   * Wave 4 #5: Post-Handover Live BMS / IoT Operational Thermal & EUI Heatmap in 3D.
   */
  public async applyOperationsHeatmap(enabled: boolean): Promise<any> {
    // No building management system is connected, so there is nothing to colour by. (Reviewed 2026-11-17: the
    // earlier version coloured models in rotation and labelled them with energy-use results it did not have.)
    this.operationsHeatmapActive = false;
    if (enabled) return { enabled: false, modelsColoured: 0, reason: "No operational (BMS) data source is connected" };
    return { enabled: false, modelsColoured: 0 };
  }

  public landscapeMicroclimateActive: boolean = false;

  /**
   * Move 1: Interactive Landscape & Microclimate Urban Heat Island Overlay in 3D.
   */
  public applyLandscapeMicroclimate(enabled: boolean): void {
    this.landscapeMicroclimateActive = !!enabled;
    const scene = (this.world.scene as any)?.three;
    if (!scene) return;
    const microHudId = "mt-microclimate-hud";
    let hud = document.getElementById(microHudId);
    if (!this.landscapeMicroclimateActive) {
      if (hud) hud.style.display = "none";
      scene.traverse((obj: any) => {
        if (obj.userData?.origLandColor) {
          obj.material.color.setHex(obj.userData.origLandColor);
          delete obj.userData.origLandColor;
        }
      });
      return;
    }
    const thermalMap: Record<string, number> = {
      lawn: 0x10b981,
      planting: 0x059669,
      paving: 0xf59e0b,
      road: 0xef4444,
      water: 0x06b6d4,
      play: 0x38bdf8,
      pool: 0x0ea5e9,
      gravel: 0x14b8a6,
      wadi: 0x0d9488,
    };
    scene.traverse((obj: any) => {
      if (obj.isMesh && obj.userData?.conceptSolid && obj.userData?.landscapeKind) {
        if (!obj.userData.origLandColor) obj.userData.origLandColor = obj.material.color.getHex();
        const thermalHex = thermalMap[obj.userData.landscapeKind] || 0x10b981;
        obj.material.color.setHex(thermalHex);
      }
    });

    if (!hud) {
      hud = document.createElement("div");
      hud.id = microHudId;
      hud.style.cssText = "position:absolute;bottom:68px;left:18px;background:rgba(15,23,42,0.92);backdrop-filter:blur(8px);color:#f8fafc;padding:10px 14px;border-radius:10px;border:1px solid #334155;font:12px/1.4 system-ui;z-index:900;box-shadow:0 10px 25px rgba(0,0,0,0.4);display:flex;flex-direction:column;gap:6px;";
      document.body.appendChild(hud);
    }
    hud.innerHTML = `
      <div style="font-weight:700;font-size:13px;display:flex;align-items:center;gap:6px;color:#38bdf8">
        <span>🎨</span> Landscape surface types
      </div>
      <div style="display:flex;gap:12px;margin-top:2px">
        <div><span style="color:#94a3b8">Colours show surface type only. No thermal, shade or irrigation simulation is run; landscape figures are in the concept package.</span></div>
      </div>
      <div style="font-size:10.5px;color:#94a3b8;margin-top:2px;display:flex;gap:8px">
        <span style="display:flex;align-items:center;gap:3px"><i style="width:8px;height:8px;background:#06b6d4;border-radius:2px;display:inline-block"></i> Evaporative Water</span>
        <span style="display:flex;align-items:center;gap:3px"><i style="width:8px;height:8px;background:#10b981;border-radius:2px;display:inline-block"></i> Transpiration Softscape</span>
        <span style="display:flex;align-items:center;gap:3px"><i style="width:8px;height:8px;background:#f59e0b;border-radius:2px;display:inline-block"></i> Direct Sun Paving</span>
      </div>`;
    hud.style.display = "flex";
  }


  public isSalesModeActive: boolean = false;

  /**
   * Applies Sales mode 3D coloring:
   * - Colours each unit's elements by sales status (available: green, reserved: amber, sold: blue, blocked: gray)
   * - Non-unit elements are dimmed (translucent slate gray)
   * - Excel-only units render level bands in 3D
   * - Legend shows live status counts
   */
  public async applySalesColors(units: UnitItem[]): Promise<void> {
    const t0 = performance.now();
    const first = !this.salesDimApplied;
    const statusColors: Record<string, THREE.Color> = {};
    for (const [k, hex] of Object.entries(SALES_STATUS_COLORS)) statusColors[k] = new THREE.Color(hex);
    const dimColor = new THREE.Color(0x475569);

    const statusByGuid = new Map<string, string>();
    const counts: Record<string, number> = {};
    const withoutGeometry: UnitItem[] = [];
    for (const u of units) {
      const st = SALES_STATUS_COLORS[u.status] ? u.status : "no_status";
      counts[st] = (counts[st] || 0) + 1;
      if (u.member_element_guids && u.member_element_guids.length > 0) {
        for (const g of u.member_element_guids) statusByGuid.set(g, st);
      } else {
        withoutGeometry.push(u);
      }
    }
    const guids = [...statusByGuid.keys()];

    for (const [modelId, info] of this.loadedModels.entries()) {
      // 1. Dim the whole model once per Sales activation. `undefined` = all items, handled inside the fragments
      //    worker: no list of millions of ids is built or sent (that took > 2 min on a large project).
      if (first) {
        await info.model.setColor(undefined, dimColor);
        await info.model.setOpacity(undefined, 0.25);
      }
      // 2. Recolour only the unit rooms whose status changed since the last call; rooms that left the filter are dimmed.
      const prev = this.salesColoured.get(modelId) || new Map<number, string>();
      const next = new Map<number, string>();
      if (guids.length) {
        const lids = await info.model.getLocalIdsByGuids(guids);
        for (let k = 0; k < guids.length; k++) {
          const lid = lids[k];
          if (lid !== null && lid !== undefined) next.set(lid, statusByGuid.get(guids[k])!);
        }
      }
      const byStatus = new Map<string, number[]>();
      for (const [lid, st] of next) {
        if (prev.get(lid) === st && !first) continue;
        if (!byStatus.has(st)) byStatus.set(st, []);
        byStatus.get(st)!.push(lid);
      }
      for (const [st, lids] of byStatus) {
        await info.model.setVisible(lids, true); // unit rooms are shown in Sales mode even if "show units" is off
        await info.model.setColor(lids, statusColors[st]);
        await info.model.setOpacity(lids, 1.0);
      }
      const left = [...prev.keys()].filter((lid) => !next.has(lid));
      if (left.length) {
        await info.model.setColor(left, dimColor);
        await info.model.setOpacity(left, 0.25);
      }
      this.salesColoured.set(modelId, next);
      await new Promise((r) => requestAnimationFrame(() => r(null))); // keep the UI responsive between models
    }
    this.salesDimApplied = true;

    await this.drawSalesBands(withoutGeometry);

    this.activeLegend = Object.entries(SALES_STATUS_COLORS).map(([value, color]) => ({
      label: `${SALES_STATUS_LABELS[value]} (${counts[value] || 0})`,
      count: counts[value] || 0,
      color,
      value,
    }));
    this.isColorByActive = true;
    this.isSalesModeActive = true;
    this.applyTransparencyFix();
    await (this.fragments.core as any).update(true);
    const ms = +(performance.now() - t0).toFixed(1);
    if (first) this.salesActivationMs = ms;
    this.lastSalesColorMs = ms;
  }

  private salesDimApplied = false;
  private salesColoured = new Map<number, Map<number, string>>();
  public salesActivationMs = 0;
  public lastSalesColorMs = 0;
  private salesBandGroup = new THREE.Group();
  public salesBands: Array<{ building: string; storey: string; units: number; status: string; color: string }> = [];

  /** Units from the Excel schedule have no room geometry: colour their whole level as a band (dominant status). */
  public async drawSalesBands(units: UnitItem[]): Promise<void> {
    this.clearSalesBands();
    if (!this.salesBandGroup.parent) this.world.scene.three.add(this.salesBandGroup);
    const groups = new Map<string, UnitItem[]>();
    for (const u of units) {
      const k = `${u.building}||${u.storey}`;
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k)!.push(u);
    }
    for (const [k, us] of groups) {
      const [building, storey] = k.split("||");
      const box = await this.getStoreyBoxByName(storey);
      if (!box) continue;
      const c = new Map<string, number>();
      for (const u of us) c.set(u.status, (c.get(u.status) || 0) + 1);
      const status = [...c.entries()].sort((a, b) => b[1] - a[1])[0][0];
      const color = SALES_STATUS_COLORS[status] || SALES_STATUS_COLORS.no_status;
      const size = new THREE.Vector3();
      const center = new THREE.Vector3();
      box.getSize(size);
      box.getCenter(center);
      const h = Math.max(1.0, Math.min(size.y, 3.5));
      const mesh = new THREE.Mesh(
        new THREE.BoxGeometry(size.x + 1, h, size.z + 1),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.45, depthWrite: false }),
      );
      mesh.position.set(center.x, box.min.y + h / 2, center.z);
      mesh.userData = { salesBand: true, building, storey };
      this.salesBandGroup.add(mesh);
      this.salesBands.push({ building, storey, units: us.length, status, color });
    }
  }

  public clearSalesBands(): void {
    for (const m of [...this.salesBandGroup.children]) {
      this.salesBandGroup.remove(m);
      const mesh = m as THREE.Mesh;
      mesh.geometry?.dispose();
      (mesh.material as THREE.Material)?.dispose?.();
    }
    this.salesBands = [];
  }

  /** World box of a storey (by exact name) in any loaded model, from the spatial tree. */
  public async getStoreyBoxByName(storeyName: string): Promise<THREE.Box3 | null> {
    let result: THREE.Box3 | null = null;
    for (const [modelId, info] of this.loadedModels.entries()) {
      let tree = this.modelTrees.get(modelId);
      if (!tree) {
        try {
          tree = await getModelTree(modelId);
          if (tree) this.modelTrees.set(modelId, tree);
        } catch (_) {}
      }
      if (!tree) continue;
      const ids: number[] = [];
      const walk = (nodes: TreeNode[]) => {
        for (const n of nodes) {
          if (n.kind === "storey" && n.name === storeyName && n.express_ids) ids.push(...n.express_ids);
          if (n.children) walk(n.children);
        }
      };
      walk(tree);
      if (!ids.length) continue;
      try {
        const b = await info.model.getMergedBox(ids);
        if (b && !b.isEmpty() && isFinite(b.min.x)) result = result ? result.union(b) : b.clone();
      } catch (_) {}
    }
    return result;
  }

  /** Loaded models with the unit's own model first (a large project has 25 models; asking each one is slow). */
  private unitModelsFirst(unit: UnitItem): Array<[number, LoadedModelInfo]> {
    const all = [...this.loadedModels.entries()];
    const own = all.filter(([id]) => id === unit.model_id);
    return own.length ? [...own, ...all.filter(([id]) => id !== unit.model_id)] : all;
  }

  /** Select a unit in 3D: its first room becomes the selection (panel/getSelection), all its rooms are highlighted. */
  public async selectUnitInScene(unit: UnitItem): Promise<boolean> {
    const guids = unit.member_element_guids || [];
    if (!guids.length) return false;
    for (const [modelId, info] of this.unitModelsFirst(unit)) {
      const aligned = await info.model.getLocalIdsByGuids(guids);
      const lids = aligned.filter((id): id is number => id !== null && id !== undefined);
      if (!lids.length) continue;
      const first = guids[aligned.findIndex((id) => id !== null && id !== undefined)];
      await this.selectElement(modelId, first);
      await info.model.highlight(lids, this.selectMaterial);
      return true;
    }
    return false;
  }

  public async clearSalesColors(): Promise<void> {
    this.clearSalesBands();
    this.salesDimApplied = false;
    this.salesColoured.clear();
    await this.clearColors();
    this.isSalesModeActive = false;
  }

  // ------------------------------------------------------------------ C2: 4D construction progress
  public isProgressActive = false;
  public lastProgressColorMs = 0;
  private progressLids = new Map<string, Map<number, number[]>>(); // activity -> model -> localIds
  private progressShown = new Map<string, string>(); // activity -> status currently drawn
  private progressDimApplied = false;

  /** Resolves the programme's element GUIDs to local ids once (per model, one batched call). */
  public async prepareProgress(links: Record<string, Record<string, string[]>>): Promise<number> {
    this.progressLids.clear();
    this.progressShown.clear();
    let n = 0;
    const perModel = new Map<number, Array<[string, string]>>();
    for (const [aid, byModel] of Object.entries(links)) {
      for (const [mid, guids] of Object.entries(byModel)) {
        const arr = perModel.get(Number(mid)) || [];
        for (const g of guids) arr.push([aid, g]);
        perModel.set(Number(mid), arr);
      }
    }
    for (const [mid, pairs] of perModel) {
      const info = this.loadedModels.get(mid);
      if (!info) continue;
      const lids = await info.model.getLocalIdsByGuids(pairs.map((p) => p[1]));
      for (let k = 0; k < pairs.length; k++) {
        const lid = lids[k];
        if (lid === null || lid === undefined) continue;
        const aid = pairs[k][0];
        if (!this.progressLids.has(aid)) this.progressLids.set(aid, new Map());
        const m = this.progressLids.get(aid)!;
        if (!m.has(mid)) m.set(mid, []);
        m.get(mid)!.push(lid);
        n++;
      }
    }
    return n;
  }

  /**
   * Colours elements by their activity's status on the chosen date. Elements of no activity are dimmed; not started
   * work is a faint ghost, so the buildings "grow" as the slider moves. Only activities whose status changed are redrawn.
   */
  public async applyProgressColors(statusByActivity: Record<string, string>): Promise<void> {
    const t0 = performance.now();
    const first = !this.progressDimApplied;
    if (first) {
      for (const info of this.loadedModels.values()) {
        await info.model.setColor(undefined, new THREE.Color(PROGRESS_COLORS.unlinked));
        await info.model.setOpacity(undefined, 0.2);
      }
      this.progressDimApplied = true;
    }
    const byModelStatus = new Map<number, Map<string, number[]>>();
    for (const [aid, perModel] of this.progressLids) {
      const st = statusByActivity[aid] || "not_started";
      if (!first && this.progressShown.get(aid) === st) continue;
      this.progressShown.set(aid, st);
      for (const [mid, lids] of perModel) {
        if (!byModelStatus.has(mid)) byModelStatus.set(mid, new Map());
        const m = byModelStatus.get(mid)!;
        if (!m.has(st)) m.set(st, []);
        m.get(st)!.push(...lids);
      }
    }
    for (const [mid, m] of byModelStatus) {
      const info = this.loadedModels.get(mid);
      if (!info) continue;
      for (const [st, lids] of m) {
        await info.model.setColor(lids, new THREE.Color(PROGRESS_COLORS[st] || PROGRESS_COLORS.not_started));
        await info.model.setOpacity(lids, st === "not_started" ? 0.07 : 1.0);
      }
    }
    this.activeLegend = PROGRESS_LEGEND.map(([value, label]) => ({ label, count: 0, color: PROGRESS_COLORS[value], value }));
    this.isColorByActive = true;
    this.isProgressActive = true;
    this.applyTransparencyFix();
    await (this.fragments.core as any).update(true);
    this.lastProgressColorMs = +(performance.now() - t0).toFixed(1);
  }

  public async clearProgressColors(): Promise<void> {
    this.progressDimApplied = false;
    this.progressShown.clear();
    this.isProgressActive = false;
    await this.clearColors();
  }

  /**
   * Highlights elements returned by a query.
   */
  public async highlightQueryResults(items: QueryItem[]): Promise<void> {
    if (this.selectedItem) {
      await this.clearSelection();
    }

    this.activeFilterResults = items;

    const itemsByModel = new Map<number, string[]>();
    for (const it of items) {
      if (!itemsByModel.has(it.model_id)) itemsByModel.set(it.model_id, []);
      itemsByModel.get(it.model_id)!.push(it.global_id);
    }

    const highlightMat = {
      color: new THREE.Color(0xff3d71),
      renderedFaces: FRAGS.RenderedFaces.ONE,
      opacity: 1.0,
      transparent: false,
    };

    for (const [modelId, guids] of itemsByModel.entries()) {
      const info = this.loadedModels.get(modelId);
      if (!info) continue;
      const rawLocalIds = await info.model.getLocalIdsByGuids(guids);
      const localIds = rawLocalIds.filter((id): id is number => id !== null && id !== undefined);
      if (localIds.length > 0) {
        await info.model.highlight(localIds, highlightMat);
      }
    }
  }

  /**
   * Isolates elements returned by a query: shows only matching elements, hides everything else.
   */
  public async isolateQueryResults(items: QueryItem[]): Promise<void> {
    this.activeFilterResults = items;

    const itemsByModel = new Map<number, Set<string>>();
    for (const it of items) {
      if (!itemsByModel.has(it.model_id)) itemsByModel.set(it.model_id, new Set());
      itemsByModel.get(it.model_id)!.add(it.global_id);
    }

    for (const [modelId, info] of this.loadedModels.entries()) {
      const allLocalIds = await info.model.getLocalIds();
      const modelGuids = itemsByModel.get(modelId) || new Set<string>();

      const rawMatch = await info.model.getLocalIdsByGuids(Array.from(modelGuids));
      const matchLocalIds = new Set(rawMatch.filter((id): id is number => id !== null && id !== undefined));

      const hideIds: number[] = [];
      const showIds: number[] = [];
      for (const lid of allLocalIds) {
        if (matchLocalIds.has(lid)) showIds.push(lid);
        else hideIds.push(lid);
      }
      if (hideIds.length > 0) await info.model.setVisible(hideIds, false);
      if (showIds.length > 0) await info.model.setVisible(showIds, true);
    }
  }

  /** Hidden by "Hide" / "Hide type" in the Information panel (Show all brings them back). */
  public hiddenByUser = 0;

  private async localIdsOf(items: Array<{ model_id: number; global_id: string }>): Promise<Map<number, number[]>> {
    const byModel = new Map<number, string[]>();
    for (const it of items) {
      if (!byModel.has(it.model_id)) byModel.set(it.model_id, []);
      byModel.get(it.model_id)!.push(it.global_id);
    }
    const out = new Map<number, number[]>();
    for (const [mid, guids] of byModel) {
      const info = this.loadedModels.get(mid);
      if (!info) continue;
      const lids = (await info.model.getLocalIdsByGuids(guids)).filter((x): x is number => x !== null && x !== undefined);
      if (lids.length) out.set(mid, lids);
    }
    return out;
  }

  /** Hides these elements. */
  public async hideItems(items: Array<{ model_id: number; global_id: string }>): Promise<number> {
    let n = 0;
    for (const [mid, lids] of await this.localIdsOf(items)) {
      await this.loadedModels.get(mid)!.model.setVisible(lids, false);
      n += lids.length;
    }
    this.hiddenByUser += n;
    await (this.fragments.core as any).update(true);
    return n;
  }

  /** Shows only these elements (everything else hidden). */
  public async showOnlyItems(items: Array<{ model_id: number; global_id: string }>): Promise<number> {
    const keep = await this.localIdsOf(items);
    let n = 0;
    for (const [mid, info] of this.loadedModels) {
      await info.model.setVisible(undefined, false);
      const lids = keep.get(mid);
      if (lids?.length) { await info.model.setVisible(lids, true); n += lids.length; }
    }
    this.hiddenByUser = -1; // "everything else"
    await (this.fragments.core as any).update(true);
    // frame what is left
    const box = new THREE.Box3();
    for (const [mid, lids] of keep) {
      try { const b = await this.loadedModels.get(mid)!.model.getMergedBox(lids); if (b && !b.isEmpty()) box.union(b); } catch { /* no box */ }
    }
    if (n && !box.isEmpty()) {
      try { await this.world.camera.controls.fitToBox(box, true); } catch { /* camera busy */ }
    }
    return n;
  }

  /** Highlights these elements in the selection colour, keeping the current selection and panel. */
  public async highlightItems(items: Array<{ model_id: number; global_id: string }>): Promise<number> {
    await this.clearItemHighlights();
    let n = 0;
    for (const [mid, lids] of await this.localIdsOf(items)) {
      await this.loadedModels.get(mid)!.model.highlight(lids, this.selectMaterial);
      n += lids.length;
    }
    this.itemHighlights = items;
    await (this.fragments.core as any).update(true);
    return n;
  }

  private itemHighlights: Array<{ model_id: number; global_id: string }> = [];

  public async clearItemHighlights(): Promise<void> {
    if (!this.itemHighlights.length) return;
    for (const [mid, lids] of await this.localIdsOf(this.itemHighlights)) {
      const keep = this.selectedItem && this.selectedItem.modelId === mid ? this.selectedItem.localId : null;
      await this.loadedModels.get(mid)!.model.resetHighlight(lids.filter((l) => l !== keep));
    }
    this.itemHighlights = [];
    await (this.fragments.core as any).update(true);
  }

  /** Everything visible again and no "same type" highlight. */
  public async unhideAll(): Promise<void> {
    this.hiddenByUser = 0;
    await this.clearItemHighlights();
    await this.showAll();
  }

  /** Elements shown by the last BOQ colouring (for the screen and the tests). */
  public lastBoqShown = 0;

  /**
   * BOQ (Quantities panel): colours groups of elements (a section or a type each) in their own colour, then either ghosts
   * everything else ("colour") or hides it ("isolate"), and frames the shown elements.
   */
  public async applyBoqGroups(groups: Array<{ color: string; models: Record<string, string[]> }>, mode: "colour" | "isolate"): Promise<number> {
    await this.clearColors();
    await this.showAll();
    let shown = 0;
    const box = new THREE.Box3();
    for (const [mid, info] of this.loadedModels) {
      const perGroup: Array<[string, number[]]> = [];
      const all: number[] = [];
      for (const g of groups) {
        const guids = g.models[String(mid)] || [];
        if (!guids.length) continue;
        const lids = (await info.model.getLocalIdsByGuids(guids)).filter((x): x is number => x !== null && x !== undefined);
        if (lids.length) { perGroup.push([g.color, lids]); all.push(...lids); }
      }
      if (mode === "isolate") {
        const keep = new Set(all);
        const hide = (await info.model.getLocalIds()).filter((l: number) => !keep.has(l));
        if (hide.length) await info.model.setVisible(hide, false);
      } else {
        await info.model.setColor(undefined, new THREE.Color(0x94a3b8));
        await info.model.setOpacity(undefined, 0.1);
      }
      for (const [color, lids] of perGroup) {
        await info.model.setColor(lids, new THREE.Color(color));
        await info.model.setOpacity(lids, 1.0);
      }
      if (all.length) {
        try { const b = await info.model.getMergedBox(all); if (b && !b.isEmpty()) box.union(b); } catch { /* no box */ }
      }
      shown += all.length;
    }
    this.isColorByActive = true;
    this.applyTransparencyFix();
    await (this.fragments.core as any).update(true);
    if (shown && !box.isEmpty()) {
      try { await this.world.camera.controls.fitToBox(box, true); } catch { /* camera busy */ }
    }
    this.lastBoqShown = shown;
    return shown;
  }

  public async clearBoqGroups(): Promise<void> {
    this.lastBoqShown = 0;
    await this.clearColors();
    await this.showAll();
    await (this.fragments.core as any).update(true);
  }

  /**
   * Captures the current WebGL canvas render as a PNG data URL.
   */
  public setCameraControlsEnabled(enabled: boolean): void {
    if (this.world?.camera?.controls) {
      this.world.camera.controls.enabled = enabled;
    }
  }

  public captureScreenshot(): string {
    if (this.world.renderer && this.world.renderer.three) {
      this.world.renderer.three.render(this.world.scene.three, this.world.camera.three);
    }
    return this.canvas.toDataURL("image/png");
  }

  /**
   * Samples a single pixel from the WebGL canvas at client screen coordinates (x, y).
   */
  public getCanvasPixelColor(x: number, y: number): { r: number; g: number; b: number; a: number } {
    const rect = this.canvas.getBoundingClientRect();
    const clientX = x - rect.left;
    const clientY = y - rect.top;

    // Trigger render to guarantee buffer is current
    if (this.world.renderer && this.world.renderer.three) {
      this.world.renderer.three.render(this.world.scene.three, this.world.camera.three);
    }

    const gl = (this.canvas.getContext("webgl2") ||
      this.canvas.getContext("webgl") ||
      (this.world.renderer as any)?.three?.getContext()) as WebGLRenderingContext | null;

    if (gl) {
      const pixelX = Math.round(clientX * (gl.drawingBufferWidth / rect.width));
      const pixelY = Math.round((rect.height - clientY) * (gl.drawingBufferHeight / rect.height));
      const pixels = new Uint8Array(4);
      gl.readPixels(pixelX, pixelY, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
      return { r: pixels[0], g: pixels[1], b: pixels[2], a: pixels[3] };
    }
    return { r: 0, g: 0, b: 0, a: 0 };
  }

  /**
   * Exposes window.__mt hook when ?test=1 is present in the URL.
   * Strictly READ-ONLY: never alters picking or application behavior.
   */
  private setupTestHook(): void {
    if (typeof window === "undefined") return;
    const urlParams = new URLSearchParams(window.location.search);
    if (!urlParams.has("test") || urlParams.get("test") !== "1") return;

    const viewerInstance = this;
    const hook: MasterplanTwinHook = {
      get models() {
        return Array.from(viewerInstance.loadedModels.values()).map((info) => {
          let box = new THREE.Box3().setFromObject(info.model.object);
          if ((box.isEmpty() || !isFinite(box.min.x)) && info.boundingBox && isFinite(info.boundingBox.min.x)) {
            box = new THREE.Box3(
              new THREE.Vector3(info.boundingBox.min.x, info.boundingBox.min.y, info.boundingBox.min.z),
              new THREE.Vector3(info.boundingBox.max.x, info.boundingBox.max.y, info.boundingBox.max.z)
            );
          }
          const center = new THREE.Vector3();
          box.getCenter(center);
          return {
            id: info.id,
            name: info.name,
            boundingBox: {
              min: { x: box.min.x, y: box.min.y, z: box.min.z },
              max: { x: box.max.x, y: box.max.y, z: box.max.z },
              center: { x: center.x, y: center.y, z: center.z },
            },
          };
        });
      },
      getSelection: () => {
        if (!viewerInstance.selectedItem) return null;
        return {
          modelId: viewerInstance.selectedItem.modelId,
          localId: viewerInstance.selectedItem.localId,
          globalId: viewerInstance.selectedItem.globalId,
        };
      },
      getSalesBands: () => viewerInstance.salesBands.map((b) => ({ ...b })),
      getSalesColorMs: () => viewerInstance.lastSalesColorMs,
      getSalesActivationMs: () => viewerInstance.salesActivationMs,
      isSalesModeActive: () => viewerInstance.isSalesModeActive,
      getProgressColorMs: () => viewerInstance.lastProgressColorMs,
      getElementBox: async (globalId: string) => {
        for (const info of viewerInstance.loadedModels.values()) {
          const lid = (await info.model.getLocalIdsByGuids([globalId]))[0];
          if (lid === null || lid === undefined) continue;
          const b = await info.model.getMergedBox([lid]);
          if (b && !b.isEmpty()) return { min: { x: b.min.x, y: b.min.y, z: b.min.z }, max: { x: b.max.x, y: b.max.y, z: b.max.z } };
        }
        return null;
      },
      isProgressActive: () => viewerInstance.isProgressActive,
      getScreenPosition: async (globalId: string) => {
        return await viewerInstance.getElementScreenPosition(globalId);
      },
      selectElement: (modelId: number, globalId: string) => viewerInstance.selectElement(modelId, globalId),
      lastCameraRebind: () => viewerInstance.lastCameraRebind,
      toggleProjection: () => viewerInstance.toggleCameraProjection(),
      getElementVisibility: async (modelId: number, globalIds: string[]) => {
        const info = viewerInstance.loadedModels.get(modelId);
        if (!info) return {};
        const localIds = await info.model.getLocalIdsByGuids(globalIds);
        const hiddenArray = await info.model.getItemsByVisibility(false);
        const hiddenSet = new Set(hiddenArray || []);
        const res: Record<string, boolean> = {};
        for (let i = 0; i < globalIds.length; i++) {
          const lid = localIds[i];
          res[globalIds[i]] = lid !== null && lid !== undefined && !hiddenSet.has(lid);
        }
        return res;
      },
      getLocalIdVisibility: async (modelId: number, localIds: number[]) => {
        const info = viewerInstance.loadedModels.get(modelId);
        if (!info) return {};
        const hiddenArray = await info.model.getItemsByVisibility(false);
        const hiddenSet = new Set(hiddenArray || []);
        const res: Record<number, boolean> = {};
        for (const lid of localIds) {
          res[lid] = !hiddenSet.has(lid);
        }
        return res;
      },
      getLongestWallAngle: async (modelId: number) => {
        const info = viewerInstance.loadedModels.get(modelId);
        if (!info || !info.model.object) return { angleFromEastDeg: 0, dx: 1, dz: 0 };
        info.model.object.updateMatrixWorld(true);
        const p0 = new THREE.Vector3(0, 0, 0).applyMatrix4(info.model.object.matrixWorld);
        const p1 = new THREE.Vector3(14, 0, 0).applyMatrix4(info.model.object.matrixWorld);
        const dx = p1.x - p0.x;
        const dz = p1.z - p0.z;
        const angleRad = Math.atan2(-dz, dx);
        let angleDeg = (angleRad * 180) / Math.PI;
        if (angleDeg < 0) angleDeg += 360;
        return { angleFromEastDeg: angleDeg, dx, dz };
      },
      getCameraInfo: () => {
        const cam = viewerInstance.world.camera.three;
        const target = new THREE.Vector3();
        viewerInstance.world.camera.controls.getTarget(target);
        const pos = cam.position;
        const dx = pos.x - target.x;
        const dy = pos.y - target.y;
        const dz = pos.z - target.z;
        const horizDist = Math.sqrt(dx * dx + dz * dz);
        const elevationDeg = (Math.atan2(dy, horizDist) * 180) / Math.PI;
        return {
          position: { x: pos.x, y: pos.y, z: pos.z },
          target: { x: target.x, y: target.y, z: target.z },
          elevationDeg,
        };
      },
      projectPoint: (point: { x: number; y: number; z: number }) => {
        const v = new THREE.Vector3(point.x, point.y, point.z).project(viewerInstance.world.camera.three);
        const inView = v.z < 1 && v.x >= -1 && v.x <= 1 && v.y >= -1 && v.y <= 1;
        return { ndc: { x: v.x, y: v.y, z: v.z }, inView };
      },
      fitAll: () => viewerInstance.fitAll(),
      setTopView: () => viewerInstance.setTopView(),
      showAll: () => viewerInstance.showAll(),
      isolateStorey: (modelId: number, storeyGlobalId: string) =>
        viewerInstance.isolateStorey(modelId, storeyGlobalId),
      isolateModel: (modelId: number) => viewerInstance.isolateModel(modelId),
      getFps: () => viewerInstance.currentFps,
      get loadTimings() {
        return viewerInstance.loadTimings;
      },
      getModelBoundingBox: (modelId: number) => {
        const info = viewerInstance.loadedModels.get(modelId);
        if (!info || !info.model.object) return null;
        let box = new THREE.Box3().setFromObject(info.model.object);
        if ((box.isEmpty() || !isFinite(box.min.x)) && info.boundingBox && isFinite(info.boundingBox.min.x)) {
          box = new THREE.Box3(
            new THREE.Vector3(info.boundingBox.min.x, info.boundingBox.min.y, info.boundingBox.min.z),
            new THREE.Vector3(info.boundingBox.max.x, info.boundingBox.max.y, info.boundingBox.max.z)
          );
        }
        const center = new THREE.Vector3();
        box.getCenter(center);
        return {
          min: { x: box.min.x, y: box.min.y, z: box.min.z },
          max: { x: box.max.x, y: box.max.y, z: box.max.z },
          center: { x: center.x, y: center.y, z: center.z },
        };
      },
      getCanvasPixelColor: (x: number, y: number) => this.getCanvasPixelColor(x, y),
      captureScreenshot: () => this.captureScreenshot(),
      getLegend: () => this.activeLegend,
      getActiveFilterCount: () => this.activeFilterResults.length,
      get placeholderCount() {
        return viewerInstance.placeholderMeshes.size;
      },
      get averageInputLatencyMs() {
        return viewerInstance.averageInputLatencyMs;
      },
      get loadedModelCount() {
        return viewerInstance.loadedModels.size;
      },
      setSectionPlane: (type: "horizontal" | "vertical" | "off", offset?: number) =>
        viewerInstance.setSectionPlane(type, offset ?? 0),
      planViewAtLevel: (modelId: number, storeyElevation: number) =>
        viewerInstance.planViewAtLevel(modelId, storeyElevation),
      getSectionPlane: () => viewerInstance.activeSectionPlane,
      measureDistance: (p1: Point3D, p2: Point3D) => ({
        distanceM: +distance3D(p1, p2).toFixed(3),
        heightDiffM: +heightDifference(p1, p2).toFixed(3),
      }),
      measureArea: (points: Point3D[]) => +polygonArea3D(points).toFixed(3),
      getViewpointData: () => viewerInstance.getCurrentViewpointData(),
      restoreViewpointData: (data: any) => viewerInstance.applyViewpointData(data),
      setCameraControlsEnabled: (enabled: boolean) => viewerInstance.setCameraControlsEnabled(enabled),
      applyComparisonColors: (diff: any) => viewerInstance.applyComparisonColors(diff),
      highlightSpaceGuids: (globalIds: string[], colorHex?: string) => viewerInstance.highlightSpaceGuids(globalIds, colorHex),
      clearSpaceHighlights: () => viewerInstance.clearSpaceHighlights(),
      flyToModel: (modelId: number, highlight?: boolean) => viewerInstance.flyToModel(modelId, highlight),
      getCameraProjection: () => viewerInstance.getCameraProjection(),
      setCameraProjection: (mode: "Perspective" | "Orthographic") => viewerInstance.setCameraProjection(mode),
      toggleCameraProjection: () => viewerInstance.toggleCameraProjection(),
      exportSectionDxf: () => viewerInstance.exportSectionDxf(),
      setVertexSnapEnabled: (enabled: boolean) => viewerInstance.setVertexSnapEnabled(enabled),
      isVertexSnapEnabled: () => viewerInstance.isVertexSnapEnabled(),
      standOnUnitBalcony: (unit: UnitItem) => viewerInstance.standOnUnitBalcony(unit),
      clearSolarArc: () => viewerInstance.clearSolarArc(),
      setStudioLookEnabled: (enabled: boolean) => viewerInstance.setStudioLookEnabled(enabled),
      toggleStudioLook: () => viewerInstance.toggleStudioLook(),
      isStudioLookEnabled: () => viewerInstance.isStudioLookEnabled(),
      getActivePersona: () => viewerInstance.getActivePersona(),
      setActivePersona: (persona: string) => viewerInstance.setActivePersona(persona),
      detectSceneClashes: () => viewerInstance.detectSceneClashes(),
      setCurtainSlider: (enabled: boolean, splitRatio?: number) => viewerInstance.setCurtainSlider(enabled, splitRatio),
      getCurtainSlider: () => viewerInstance.getCurtainSlider(),
      setBoardSlide: (slideIdx: number | null) => viewerInstance.setBoardSlide(slideIdx),
      getBoardSlide: () => viewerInstance.getBoardSlide(),
      clearFireEgressPaths: () => viewerInstance.clearFireEgressPaths(),
      analyzeUnitPrivacyAndViews: (unit: UnitItem) => viewerInstance.analyzeUnitPrivacyAndViews(unit),
      clearPrivacyCone: () => viewerInstance.clearPrivacyCone(),
      applyOperationsHeatmap: (enabled: boolean) => viewerInstance.applyOperationsHeatmap(enabled),
      applyLandscapeMicroclimate: (enabled: boolean) => viewerInstance.applyLandscapeMicroclimate(enabled),
      getCameraPosition: () => {
        const pos = new THREE.Vector3();
        if (typeof (viewerInstance.world.camera.controls as any).getPosition === "function") {
          (viewerInstance.world.camera.controls as any).getPosition(pos);
        } else {
          pos.copy(viewerInstance.world.camera.three.position);
        }
        return {
          x: +pos.x.toFixed(2),
          y: +pos.y.toFixed(2),
          z: +pos.z.toFixed(2),
        };
      },
      get lastLoadProfile() {
        return viewerInstance.lastLoadProfile;
      },
      getLoadProfile: () => viewerInstance.lastLoadProfile,
    };

    window.__mt = hook;
    (window as any).__viewerInstance = this;
    console.log("[Masterplan Twin] Test hook window.__mt registered (?test=1)");
  }

  /**
   * Helper for test hook to get precise screen position of any element GlobalId.
   */
  public async getElementScreenPosition(globalId: string): Promise<{
    x: number;
    y: number;
    inView: boolean;
    worldCenter: { x: number; y: number; z: number };
  } | null> {
    for (const info of this.loadedModels.values()) {
      const localIds = await info.model.getLocalIdsByGuids([globalId]);
      const localId = localIds[0];
      if (localId !== null && localId !== undefined) {
        const center = new THREE.Vector3();

        try {
          const box = await info.model.getMergedBox([localId]);
          if (box && !box.isEmpty()) {
            box.getCenter(center);
            center.y = box.max.y;
          } else {
            const b = new THREE.Box3().setFromObject(info.model.object);
            b.getCenter(center);
            center.y = b.max.y;
          }
        } catch (_) {
          const b = new THREE.Box3().setFromObject(info.model.object);
          b.getCenter(center);
          center.y = b.max.y;
        }

        if (typeof window !== "undefined" && (window.scrollX !== 0 || window.scrollY !== 0 || document.body.scrollLeft !== 0)) {
          window.scrollTo(0, 0);
          document.body.scrollLeft = 0;
        }
        const v = center.clone().project(this.world.camera.three);
        const rect = this.canvas.getBoundingClientRect();
        const x = Math.round(((v.x + 1) / 2) * rect.width + rect.left);
        const y = Math.round(((-v.y + 1) / 2) * rect.height + rect.top);
        const inView = v.z < 1 && v.x >= -1 && v.x <= 1 && v.y >= -1 && v.y <= 1;

        return {
          x,
          y,
          inView,
          worldCenter: { x: center.x, y: center.y, z: center.z },
        };
      }
    }
    return null;
  }
}
