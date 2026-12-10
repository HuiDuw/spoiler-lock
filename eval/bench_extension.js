/** Synthetic inference benchmark. Does not include MV3 messaging or player latency. */
const fs = require("node:fs");
const path = require("node:path");
const { performance } = require("node:perf_hooks");
const { StandaloneEngine } = require("../extension/textcnn_runtime");
const meta = require("../extension/assets/textcnn_meta.json");
const packs = require("../extension/assets/packs_bundle.json");
const cases = require("./danmaku_cases.json");

const bytes = fs.readFileSync(path.join(__dirname, "../extension/assets/textcnn_int8.bin"));
const weights = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
const runs = 20;
for (const n of [500, 2000]) {
  for (const distinct of [false, true]) {
    const items = Array.from({ length: n }, (_, i) => ({
      id: String(i),
      text: cases[i % cases.length].text + (distinct ? String(i) : ""),
    }));
    const timings = [];
    let blocked;
    for (let i = 0; i < runs; i++) {
      const engine = new StandaloneEngine();
      engine.loadModel(weights, meta);
      const start = performance.now();
      const { stats } = engine.filterBatchStandalone("steins_gate", 5, items, packs);
      timings.push(performance.now() - start);
      if (blocked !== undefined && blocked !== stats.blocked_count) throw Error("Inconsistent decisions");
      blocked = stats.blocked_count;
    }
    timings.sort((a, b) => a - b);
    const percentile = p => timings[Math.ceil(p * runs) - 1].toFixed(1);
    console.log(n, distinct ? "numbered" : "repeated", { blocked, runs, p50_ms: percentile(.5), p95_ms: percentile(.95) });
  }
}
