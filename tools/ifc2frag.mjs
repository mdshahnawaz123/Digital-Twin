#!/usr/bin/env node
/**
 * Masterplan Twin - IFC to Fragments (3.x) Conversion CLI
 * Usage:
 *   node tools/ifc2frag.mjs <input.ifc> <output.frag> [--json-guids <guids.json>]
 *   node tools/ifc2frag.mjs --read-guids <target.frag>
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import * as FRAGS from "@thatopen/fragments";
import * as flatbuffers from "flatbuffers";
import pako from "pako";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

export function readGuidsFromFragBuffer(fragBuffer) {
  const rawBytes = pako.inflate(fragBuffer);
  const bb = new flatbuffers.ByteBuffer(rawBytes);
  const model = FRAGS.Model.getRootAsModel(bb);

  const guids = [];
  const items = [];
  const count = model.guidsLength();
  for (let i = 0; i < count; i++) {
    const guid = model.guids(i);
    const localId = model.guidsItems(i);
    if (guid) {
      guids.push(guid);
      items.push({
        guid,
        localId,
      });
    }
  }
  let coordOffset = null;
  const meshes = model.meshes();
  if (meshes) {
    const coords = meshes.coordinates();
    if (coords) {
      const pos = coords.position();
      if (pos) {
        coordOffset = {
          x: pos.x(),
          y: pos.y(),
          z: pos.z(),
        };
      }
    }
  }

  return {
    modelGuid: model.guid(),
    guidsCount: guids.length,
    guids,
    items,
    coordOffset,
  };
}

export function readGuidsFromFragFile(fragPath) {
  const buffer = fs.readFileSync(path.resolve(fragPath));
  return readGuidsFromFragBuffer(buffer);
}

export async function convertIfcToFrag(ifcPath, fragOutputPath, options = {}) {
  const resolvedIfcPath = path.resolve(ifcPath);
  const resolvedFragPath = path.resolve(fragOutputPath);

  if (!fs.existsSync(resolvedIfcPath)) {
    throw new Error(`IFC input file not found: ${resolvedIfcPath}`);
  }

  const outDir = path.dirname(resolvedFragPath);
  if (!fs.existsSync(outDir)) {
    fs.mkdirSync(outDir, { recursive: true });
  }

  const ifcBuffer = fs.readFileSync(resolvedIfcPath);
  const fileSize = ifcBuffer.length;

  const importer = new FRAGS.IfcImporter();
  // Locate web-ifc wasm path locally
  const wasmDir = path.resolve(__dirname, "node_modules/web-ifc") + path.sep;
  importer.wasm = { path: wasmDir, absolute: true };

  // Explicitly ensure IfcSpace is included in class filter for spatial geometry
  try {
    const webIfc = await import("web-ifc");
    if (webIfc.IFCSPACE) {
      importer.classes.elements.add(webIfc.IFCSPACE);
    }
  } catch (_) {}

  const start = performance.now();
  const fragBytes = await importer.process({
    bytes: new Uint8Array(ifcBuffer),
    raw: false,
  });
  const durationMs = performance.now() - start;

  fs.writeFileSync(resolvedFragPath, Buffer.from(fragBytes));

  // Verify and read GUIDs back from generated .frag
  const inspectResult = readGuidsFromFragBuffer(fragBytes);

  if (options.jsonGuidsPath) {
    fs.writeFileSync(
      path.resolve(options.jsonGuidsPath),
      JSON.stringify(inspectResult, null, 2),
      "utf-8"
    );
  }

  const mem = process.memoryUsage();
  return {
    ifcPath: resolvedIfcPath,
    fragPath: resolvedFragPath,
    ifcSizeBytes: fileSize,
    fragSizeBytes: fragBytes.length,
    conversionTimeMs: durationMs,
    nodeRssMb: Math.round(mem.rss / (1024 * 1024)),
    nodeHeapMb: Math.round(mem.heapUsed / (1024 * 1024)),
    guidsCount: inspectResult.guidsCount,
    modelGuid: inspectResult.modelGuid,
    guids: inspectResult.guids,
    coordOffset: inspectResult.coordOffset,
  };
}

async function main() {
  const args = process.argv.slice(2);

  if (args.length === 0 || args.includes("--help") || args.includes("-h")) {
    console.log("Usage:");
    console.log("  node tools/ifc2frag.mjs <input.ifc> <output.frag> [--json-guids <guids.json>]");
    console.log("  node tools/ifc2frag.mjs --read-guids <target.frag>");
    process.exit(0);
  }

  if (args[0] === "--read-guids") {
    if (!args[1]) {
      console.error("Error: --read-guids requires a target .frag path");
      process.exit(1);
    }
    const info = readGuidsFromFragFile(args[1]);
    console.log(JSON.stringify(info, null, 2));
    process.exit(0);
  }

  const inputIfc = args[0];
  const outputFrag = args[1];

  if (!inputIfc || !outputFrag) {
    console.error("Error: Both <input.ifc> and <output.frag> are required.");
    process.exit(1);
  }

  let jsonGuidsPath = null;
  const jsonFlagIndex = args.indexOf("--json-guids");
  if (jsonFlagIndex !== -1 && args[jsonFlagIndex + 1]) {
    jsonGuidsPath = args[jsonFlagIndex + 1];
  }

  const result = await convertIfcToFrag(inputIfc, outputFrag, { jsonGuidsPath });
  console.log(JSON.stringify(result, null, 2));
}

// Only execute CLI if invoked directly
if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(__filename)) {
  main().catch((err) => {
    console.error("Conversion failed:", err);
    process.exit(1);
  });
}
