import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import { execSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import * as FRAGS from "@thatopen/fragments";
import * as flatbuffers from "flatbuffers";
import pako from "pako";
import { convertIfcToFrag, readGuidsFromFragBuffer } from "../ifc2frag.mjs";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const toolsDir = path.resolve(__dirname, "..");
const repoRoot = path.resolve(toolsDir, "..");
const ownPython = path.resolve(repoRoot, "backend/.venv/Scripts/python.exe");
const pythonExe = fs.existsSync(ownPython) ? ownPython : process.env.PYTHON || "python3";

test("IfcSpace items have real 3D geometry in generated .frag", async () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_space_test_"));
  const ifcPath = path.join(tmpDir, "sample_building_a.ifc");
  const fragPath = path.join(tmpDir, "sample_building_a.frag");

  try {
    // 1. Generate Sample Building A using backend sample_generator
    const scriptFile = path.join(tmpDir, "gen.py");
    const backendPath = path.resolve(repoRoot, "backend").replace(/\\/g, "/");
    const genPy = `
import sys, pathlib, json
sys.path.insert(0, "${backendPath}")
from app.sample_generator import create_sample_building

res = create_sample_building(
    filepath=pathlib.Path(r"${ifcPath.replace(/\\/g, "/")}"),
    building_name="Building A - Residential Block",
    easting=500000.0,
    northing=2700000.0,
    elevation=10.0,
    rotation_deg=0.0,
    storeys_count=3,
    custom_units=True,
    include_map_conversion=True,
)
spaces = [e for e in res["elements"] if e["ifc_type"] == "IfcSpace"]
print("JSON_START" + json.dumps({
    "spaceCount": len(spaces),
    "spaceGuids": [s["global_id"] for s in spaces],
    "firstSpaceName": spaces[0]["name"],
    "firstSpaceGuid": spaces[0]["global_id"],
}) + "JSON_END")
`;
    fs.writeFileSync(scriptFile, genPy.trim(), "utf-8");
    const pyOutput = execSync(`"${pythonExe}" "${scriptFile}"`, {
      cwd: path.resolve(repoRoot, "backend"),
      encoding: "utf-8",
    });

    const info = JSON.parse(pyOutput.split("JSON_START")[1].split("JSON_END")[0]);
    assert.equal(info.spaceCount, 6, "Building A must contain 6 IfcSpace units");
    assert.ok(info.firstSpaceGuid, "First space must have a valid GlobalId");

    // 2. Convert IFC to .frag via convertIfcToFrag
    const result = await convertIfcToFrag(ifcPath, fragPath);
    assert.ok(fs.existsSync(fragPath), "Generated .frag file must exist");
    assert.ok(result.fragSizeBytes > 0, "Fragment file must not be empty");

    // 3. Verify IfcSpace GlobalIds are present in the fragment GUID table
    const inspect = readGuidsFromFragBuffer(fs.readFileSync(fragPath));
    for (const spaceGuid of info.spaceGuids) {
      assert.ok(
        inspect.guids.includes(spaceGuid),
        `IfcSpace GlobalId ${spaceGuid} must be present in .frag GUID table`
      );
    }

    // 4. Verify that .frag contains 3D geometry representations, shells, and meshes
    const rawBytes = pako.inflate(fs.readFileSync(fragPath));
    const bb = new flatbuffers.ByteBuffer(rawBytes);
    const model = FRAGS.Model.getRootAsModel(bb);
    const meshes = model.meshes();

    assert.ok(meshes, "Model meshes container must exist");
    assert.ok(meshes.representationsLength() > 0, "Model must have geometry representations");
    assert.ok(meshes.shellsLength() > 0, "Model must contain geometry shells");
    assert.ok(meshes.meshesItemsLength() > 0, "Model must contain mesh items");

    console.log(`[TEST PASSED] IfcSpace geometry verified in .frag:`);
    console.log(`  - 6 spaces found with GUIDs: ${info.spaceGuids.join(", ")}`);
    console.log(`  - Representations count: ${meshes.representationsLength()}`);
    console.log(`  - Shells count: ${meshes.shellsLength()}`);
    console.log(`  - Mesh items count: ${meshes.meshesItemsLength()}`);
  } finally {
    try {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    } catch (_) {}
  }
});
