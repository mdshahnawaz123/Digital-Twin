import * as THREE from "three";
import type { ModelPlacement } from "./types";

/**
 * Places a Three.js Object3D or FragmentsModel in the masterplan scene.
 *
 * Coordinate transformation from Map axes (East, North, Up) to Three.js (Y-Up):
 * - East (+X_map)  -> Three.js +X = place_x
 * - Up (+Z_map)    -> Three.js +Y = place_z
 * - North (+Y_map) -> Three.js -Z = -place_y
 * - Rotation around Up (counter-clockwise from East) -> Three.js rotation.y = +place_rot_deg in radians
 *
 * If georef_source === 'none', the model is placed at the origin (0, 0, 0) with 0 rotation.
 */
export function placeModel(
  target: THREE.Object3D | { object: THREE.Object3D },
  placement: ModelPlacement,
  masterplanBox?: THREE.Box3
): THREE.Object3D {
  const obj = "object" in target && target.object instanceof THREE.Object3D ? target.object : (target as THREE.Object3D);

  if (!obj || !(obj instanceof THREE.Object3D)) {
    throw new Error("Invalid target: expected THREE.Object3D or an object with an 'object' property");
  }

  const scale = Number(placement.scale) || 1.0;
  if (scale > 0 && Math.abs(scale - 1.0) > 1e-6) {
    obj.scale.set(scale, scale, scale);
  }

  if (placement.georef_source === "none") {
    // When masterplan bounding box is present, place 30m East (Three.js +X) of masterplan bounding box max X
    const offsetX = masterplanBox && !masterplanBox.isEmpty() ? masterplanBox.max.x + 30 : 0;
    obj.position.set(offsetX, 0, 0);
    obj.rotation.set(0, 0, 0);
    obj.updateMatrix();
    obj.updateMatrixWorld(true);
    return obj;
  }

  const posX = Number(placement.place_x) || 0;
  const posY = Number(placement.place_y) || 0;
  const posZ = Number(placement.place_z) || 0;
  const rotDeg = Number(placement.place_rot_deg) || 0;

  // Map axes to Three.js Y-up
  const threeX = posX;
  const threeY = posZ;
  const threeZ = -posY === 0 ? 0 : -posY;
  const rotYRad = (rotDeg * Math.PI) / 180;

  obj.position.set(threeX, threeY, threeZ);
  obj.rotation.set(0, rotYRad, 0);
  obj.updateMatrix();
  obj.updateMatrixWorld(true);

  return obj;
}
