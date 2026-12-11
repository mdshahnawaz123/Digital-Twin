import { describe, it, expect } from "vitest";
import * as THREE from "three";
import { placeModel } from "../src/placement";

describe("placeModel", () => {
  it("translates East (place_x = 120) to Three.js x = 120", () => {
    const obj = new THREE.Object3D();
    placeModel(obj, {
      place_x: 120,
      place_y: 0,
      place_z: 0,
      place_rot_deg: 0,
      georef_source: "ifc",
    });

    expect(obj.position.x).toBe(120);
    expect(obj.position.y).toBe(0);
    expect(obj.position.z).toBe(0);
  });

  it("translates North (place_y = 50) to Three.js z = -50", () => {
    const obj = new THREE.Object3D();
    placeModel(obj, {
      place_x: 0,
      place_y: 50,
      place_z: 0,
      place_rot_deg: 0,
      georef_source: "ifc",
    });

    expect(obj.position.x).toBe(0);
    expect(obj.position.y).toBe(0);
    expect(obj.position.z).toBe(-50);
  });

  it("translates Up (place_z = 25) to Three.js y = 25", () => {
    const obj = new THREE.Object3D();
    placeModel(obj, {
      place_x: 0,
      place_y: 0,
      place_z: 25,
      place_rot_deg: 0,
      georef_source: "ifc",
    });

    expect(obj.position.x).toBe(0);
    expect(obj.position.y).toBe(25);
    expect(obj.position.z).toBe(0);
  });

  it("rotates local point (10, 0, 0) by 90 deg counter-clockwise to 10 m NORTH (Three.js z = -10)", () => {
    const obj = new THREE.Object3D();
    placeModel(obj, {
      place_x: 0,
      place_y: 0,
      place_z: 0,
      place_rot_deg: 90,
      georef_source: "ifc",
    });

    expect(obj.rotation.y).toBeCloseTo(Math.PI / 2);

    // Transform local point (10, 0, 0) into world space
    const localPoint = new THREE.Vector3(10, 0, 0);
    const worldPoint = localPoint.applyMatrix4(obj.matrixWorld);

    expect(worldPoint.x).toBeCloseTo(0, 5);
    expect(worldPoint.y).toBeCloseTo(0, 5);
    expect(worldPoint.z).toBeCloseTo(-10, 5); // 10 m North in Three.js
  });

  it("combines East, North, Up and 30 deg rotation correctly", () => {
    const obj = new THREE.Object3D();
    placeModel(obj, {
      place_x: 120,
      place_y: 60,
      place_z: 15,
      place_rot_deg: 30,
      georef_source: "ifc",
    });

    expect(obj.position.x).toBe(120);
    expect(obj.position.y).toBe(15);
    expect(obj.position.z).toBe(-60);
    expect(obj.rotation.y).toBeCloseTo((30 * Math.PI) / 180);
  });

  it("places models with georef_source 'none' at origin (0, 0, 0) with 0 rotation", () => {
    const obj = new THREE.Object3D();
    placeModel(obj, {
      place_x: 500,
      place_y: 300,
      place_z: 50,
      place_rot_deg: 45,
      georef_source: "none",
    });

    expect(obj.position.x).toBe(0);
    expect(obj.position.y).toBe(0);
    expect(obj.position.z).toBe(0);
    expect(obj.rotation.y).toBe(0);
  });

  it("places unplaced models (georef_source 'none') 30m East of masterplan box", () => {
    const obj = new THREE.Object3D();
    const mpBox = new THREE.Box3(new THREE.Vector3(0, 0, -10), new THREE.Vector3(14, 10, 0));
    placeModel(
      obj,
      {
        place_x: 0,
        place_y: 0,
        place_z: 0,
        place_rot_deg: 0,
        georef_source: "none",
      },
      mpBox
    );

    expect(obj.position.x).toBe(44); // 14 + 30 = 44m East
    expect(obj.position.y).toBe(0);
    expect(obj.position.z).toBe(0);
  });

  it("accepts object wrapping target like FragmentsModel { object: THREE.Object3D }", () => {
    const inner = new THREE.Object3D();
    const fakeFragModel = { object: inner };

    const returned = placeModel(fakeFragModel, {
      place_x: 10,
      place_y: 20,
      place_z: 5,
      place_rot_deg: 0,
      georef_source: "ifc",
    });

    expect(returned).toBe(inner);
    expect(inner.position.x).toBe(10);
    expect(inner.position.y).toBe(5);
    expect(inner.position.z).toBe(-20);
  });

  it("applies millimetre scale (scale = 0.001) to object scale", () => {
    const obj = new THREE.Object3D();
    placeModel(obj, {
      place_x: 120,
      place_y: 0,
      place_z: 0,
      place_rot_deg: 0,
      georef_source: "ifc",
      scale: 0.001,
    });

    expect(obj.position.x).toBe(120);
    expect(obj.scale.x).toBeCloseTo(0.001);
    expect(obj.scale.y).toBeCloseTo(0.001);
    expect(obj.scale.z).toBeCloseTo(0.001);

    // Transforming a local 10000 unit point (10000 mm) in local space
    const localPoint = new THREE.Vector3(10000, 0, 0);
    const worldPoint = localPoint.applyMatrix4(obj.matrixWorld);
    // 120m + 10m = 130m
    expect(worldPoint.x).toBeCloseTo(130, 4);
  });

  it("applies scale factor even when georef_source is 'none'", () => {
    const obj = new THREE.Object3D();
    placeModel(obj, {
      place_x: 0,
      place_y: 0,
      place_z: 0,
      place_rot_deg: 0,
      georef_source: "none",
      scale: 0.001,
    });

    expect(obj.position.x).toBe(0);
    expect(obj.scale.x).toBeCloseTo(0.001);
    expect(obj.scale.y).toBeCloseTo(0.001);
    expect(obj.scale.z).toBeCloseTo(0.001);
  });
});
