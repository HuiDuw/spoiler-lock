const fs = require("node:fs");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
if (Object.hasOwn(input, "precision")) require("../extension/semantic_data").precisionModel = input.precision;
const {StandaloneEngine} = require("../extension/textcnn_runtime");
const packs = require("../extension/assets/packs_bundle.json");
const b = fs.readFileSync("extension/assets/textcnn_int8.bin");
const engine = new StandaloneEngine();
engine.loadModel(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength),
  require("../extension/assets/textcnn_meta.json"));
// The offline evaluator supplies fold-specific weights in this Node process only.
if (input.model) require("../extension/semantic_data").contextModel = input.model;
const batches = input.batches || input;
const predictions = batches.map(x => engine.filterBatchStandalone(
  x.pack_id, x.episode, x.items, packs, false, x.position_ms, !process.argv.includes("--no-semantic"), x.risk_mode, x.use_context, x.use_history
).decisions.map(d => d.blocked));
if (input.audit) {
  const {classify} = require("../extension/context");
  const context = batches.map(x => x.use_context
    ? classify(x.items, x.episode, x.use_history).get(x.items.length - 1)?.label ?? null : null);
  process.stdout.write(JSON.stringify({predictions, context}));
} else process.stdout.write(JSON.stringify(predictions));
