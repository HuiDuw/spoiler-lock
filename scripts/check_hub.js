const fs = require("node:fs");
const assert = require("node:assert/strict");
const policy = require("../extension/hub_core");
const validate = require("../extension/pack_validation");
const registry = policy.catalog(require("../extension/assets/registry.json"));
const bundled = require("../extension/assets/packs_bundle.json");
globalThis.crypto ??= require("node:crypto").webcrypto;
async function check() {
  for (const p of registry.packs) {
    const path = (p.builtin ? "data" : "hub") + "/packs/" + p.id + ".json";
    const data = Buffer.from(fs.readFileSync(path,"utf8").replace(/\r\n/g,"\n"));
    const pack = await policy.verify(p,data,validate);
    if (p.builtin) assert.deepEqual(pack, validate(bundled[p.id]));
    if (p.id === policy.seed) {
      await policy.verify(p,fs.readFileSync("extension/assets/hub_seed.json"),validate);
    }
  }
}
check().catch(e => { console.error(e); process.exitCode = 1; });
