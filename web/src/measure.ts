/**
 * 3D Measurement Mathematics Utility
 * Provides exact point-to-point distance, vertical height difference,
 * and 3D planar polygon area calculation via the 3D Stokes/Shoelace theorem.
 */

export interface Point3D {
  x: number;
  y: number;
  z: number;
}

/**
 * Calculates Euclidean 3D distance between two points in metres.
 */
export function distance3D(p1: Point3D, p2: Point3D): number {
  const dx = p2.x - p1.x;
  const dy = p2.y - p1.y;
  const dz = p2.z - p1.z;
  return Math.sqrt(dx * dx + dy * dy + dz * dz);
}

/**
 * Calculates the absolute vertical height difference in metres (assuming Y is up).
 */
export function heightDifference(p1: Point3D, p2: Point3D): number {
  return Math.abs(p2.y - p1.y);
}

/**
 * Calculates the exact surface area of a 3D planar polygon in square metres.
 * Uses the 3D generalization of the Shoelace formula (vector sum of edge cross products).
 * Handles arbitrary spatial orientations (horizontal, vertical, or tilted planes).
 */
export function polygonArea3D(points: Point3D[]): number {
  const n = points.length;
  if (n < 3) return 0.0;

  let ax = 0.0;
  let ay = 0.0;
  let az = 0.0;

  for (let i = 0; i < n; i++) {
    const p1 = points[i];
    const p2 = points[(i + 1) % n];

    // Cross product sum (p1 x p2)
    ax += p1.y * p2.z - p2.y * p1.z;
    ay += p1.z * p2.x - p2.z * p1.x;
    az += p1.x * p2.y - p2.x * p1.y;
  }

  const crossMag = Math.sqrt(ax * ax + ay * ay + az * az);
  return 0.5 * crossMag;
}
