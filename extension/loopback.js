// All browser-to-Python traffic goes through the same origin and permission gates.
// The site grant covers the selected scheme and host. Requests stay on the saved port.
(function(root) {
  "use strict";
  const paths = new Set(["/api/danmaku/filter","/api/qa","/api/recap"]);
  const origins = ["http:","https:"].flatMap(scheme=>["127.0.0.1","localhost","[::1]"]
    .map(host=>scheme+"//"+host+"/*"));
  function endpoint(raw) {
    if (typeof raw !== "string") return "";
    const s = raw.trim();
    if (!/^https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?(?:\/[^?#\\]*)?$/i.test(s) ||
        /[\p{Cc}\p{Cf}]/u.test(s)) return "";
    try {
      const u = new URL(s);
      if (u.port === "0" || !origins.includes(u.protocol+"//"+u.hostname+"/*")) return "";
      return u.href.replace(/\/+$/u,"");
    } catch { return ""; }
  }
  function permission(raw) {
    const base = endpoint(raw);
    if (!base) throw Error("无效的本地服务地址");
    const u = new URL(base);
    return {origins:[u.protocol+"//"+u.hostname+"/*"]};
  }
  function command(raw,id) {
    const base = endpoint(raw);
    if (!base || !/^[a-p]{32}$/.test(id)) return "";
    const u = new URL(base);
    // Never copy free-form user input into a shell command.
    const host = u.hostname === "[::1]" ? "::1" : u.hostname;
    const flags = u.protocol === "http:" && u.pathname === "/" ?
      (host === "127.0.0.1" ? "" : " --host "+host)+(u.port === "8000" ? "" : " --port "+(u.port || "80")) : "";
    return "spoiler-lock serve --include-hub --extension-id "+id+flags;
  }
  async function allowed(raw) {
    try { return await chrome.permissions.contains(permission(raw)); }
    catch { return false; }
  }
  async function grants() {
    const current = await chrome.permissions.getAll();
    return current.origins.filter(origin=>origins.includes(origin));
  }
  let verified, generation = 0;
  function forget() {
    verified = null;
    generation++;
  }
  function send(base,path,payload,signal) {
    return fetch(base+path,{
      method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload),
      credentials:"omit",redirect:"error",referrerPolicy:"no-referrer",cache:"no-store",signal
    });
  }
  async function post(raw,path,payload,signal) {
    const base = endpoint(raw);
    if (!base || !paths.has(path)) throw Error("无效的本地服务地址");
    const version = generation;
    // An upgrade can retain legacy host grants. First verify that this is the
    // paired service, using no episode, question, or comment in the probe.
    if (!verified || verified.base !== base || performance.now() >= verified.until) {
      const result = await check(base,signal);
      if (!result.ok) throw Error(result.reason === "pairing" ? "pairing" : result.error);
    }
    const [granted,current] = await Promise.all([
      allowed(base), chrome.storage.local.get({runMode:"standalone",apiBase:"http://127.0.0.1:8000"})
    ]);
    if (!granted || version !== generation || current.runMode !== "local_backend" || endpoint(current.apiBase) !== base)
      throw Error("本机服务尚未授权");
    signal?.throwIfAborted();
    try {
      const response = await send(base,path,payload,signal);
      if (response.status === 403) {
        forget();
        throw Error("pairing");
      }
      return response;
    } catch (err) {
      if (version === generation && !signal?.aborted) forget();
      throw err;
    }
  }
  async function read(response,limit=1048576) {
    const length = response.headers.get("Content-Length");
    if (!response.body || (length !== null && (!/^\d+$/.test(length) || Number(length)>limit)))
      throw Error("服务返回数据异常");
    const reader = response.body.getReader(), decoder = new TextDecoder("utf-8",{fatal:true});
    let text = "", size = 0;
    try {
      for (;;) {
        const {value,done} = await reader.read();
        if (done) break;
        if ((size += value.byteLength) > limit) throw Error("服务返回过长");
        text += decoder.decode(value,{stream:true});
      }
      return JSON.parse(text+decoder.decode());
    } catch (err) {
      await reader.cancel().catch(()=>{});
      throw err;
    }
  }
  async function check(raw,signal=AbortSignal.timeout(3500)) {
    const base = endpoint(raw);
    const version = generation;
    verified = null;
    if (!base) return {ok:false,error:"无效的本地服务地址"};
    if (!await allowed(base)) return {ok:false,reason:"permission",error:"本机服务尚未授权，请在引擎设置中授权并保存。"};
    try {
      const response = await send(base,"/api/extension/check",{},signal);
      if (response.status === 403)
        return {ok:false,reason:"pairing",error:"服务没有允许当前扩展。请复制启动命令，重启服务后再试。"};
      if (response.status === 404 || response.status === 405)
        return {ok:false,reason:"version",error:"服务缺少扩展连接接口，请更新 Python 服务并核对地址。"};
      if (!response.ok) throw Error();
      const data = await read(response,4096);
      if (data.status !== "ok" || data.extension_api !== 1 || !["mock","openai"].includes(data.llm_mode))
        return {ok:false,reason:"version",error:"未识别到兼容的 SpoilerLock 服务，请核对地址和版本。"};
      if (!await allowed(base) || version !== generation) return {ok:false,reason:"permission",error:"本机授权已变化，请重试。"};
      verified = {base,until:performance.now()+30000};
      return {ok:true,data:{status:"ok",llm_mode:data.llm_mode}};
    } catch {
      return {ok:false,reason:"unreachable",error:"无法连接本机服务，请先启动服务并核对地址。"};
    }
  }
  const api = {endpoint,permission,origins,command,allowed,grants,post,read,check,forget};
  root.SpoilerLoopback = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
