import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const webDir = path.resolve(__dirname, "..");
const publicDir = path.resolve(webDir, "public");

if (!fs.existsSync(publicDir)) {
  fs.mkdirSync(publicDir, { recursive: true });
}

const assets = [
  {
    from: path.resolve(webDir, "node_modules/@thatopen/fragments/dist/Worker/worker.mjs"),
    to: path.resolve(publicDir, "fragments-worker.mjs"),
  },
  {
    from: path.resolve(webDir, "node_modules/web-ifc/web-ifc.wasm"),
    to: path.resolve(publicDir, "web-ifc.wasm"),
  },
  {
    from: path.resolve(webDir, "node_modules/web-ifc/web-ifc-mt.wasm"),
    to: path.resolve(publicDir, "web-ifc-mt.wasm"),
  },
];

for (const asset of assets) {
  if (fs.existsSync(asset.from)) {
    fs.copyFileSync(asset.from, asset.to);
    console.log(`Copied ${path.basename(asset.from)} -> public/${path.basename(asset.to)}`);
  } else {
    console.warn(`Source asset not found: ${asset.from}`);
  }
}
