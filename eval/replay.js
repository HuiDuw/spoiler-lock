const fs = require("node:fs");
const {StandaloneEngine} = require("../extension/textcnn_runtime");
const packs = require("../extension/assets/packs_bundle.json");
const b = fs.readFileSync("extension/assets/textcnn_int8.bin");
const engine = new StandaloneEngine();
engine.loadModel(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength),
  require("../extension/assets/textcnn_meta.json"));
const batches = JSON.parse(fs.readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(batches.map(x => engine.filterBatchStandalone(
  x.pack_id, x.episode, x.items, packs, false, x.position_ms, !process.argv.includes("--no-semantic"), x.risk_mode
).decisions.map(d => d.blocked))));
