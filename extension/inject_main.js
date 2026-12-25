/** MAIN world. Only withhold Bilibili danmaku responses, never the video. */
(function () {
  if (window.__spoilerLockInjected) return;
  window.__spoilerLockInjected = true;
  const codec = window.SpoilerLockCodec;
  const pending = new Map();
  const timeoutMs = 900;
  const isSegment = url => {
    try {
      const { pathname } = new URL(url, location.href);
      return pathname === "/x/v2/dm/web/seg.so" || pathname === "/x/v2/dm/wbi/web/seg.so";
    } catch { return false; }
  };

  function makeAbortError(signal) {
    if (signal?.reason !== undefined) return signal.reason;
    return typeof DOMException !== "undefined"
      ? new DOMException("The operation was aborted.", "AbortError")
      : Object.assign(new Error("The operation was aborted."), { name: "AbortError" });
  }

  window.addEventListener("message", event => {
    if (event.source !== window || (event.origin && event.origin !== location.origin) ||
        event.data?.type !== "SPOILER_LOCK_FILTER_RESULT") return;
    const result = event.data;
    const job = pending.get(result.requestId);
    if (!job) return;
    if (result.disabled) return job.finish(true);
    job.strict = result.strict !== false;
    if (Array.isArray(result.safeIds)) {
      for (const id of result.safeIds) job.safe.add(id);
    }
    if (Array.isArray(result.blockedIds)) {
      for (const id of result.blockedIds) job.blocked.add(id);
    }
    if (result.done) job.finish(false);
  });

  async function filter(buffer, onRegisterCancel = null) {
    let decoded;
    try {
      decoded = codec.decodeSegReply(buffer);
    } catch {
      // Preserve the player's protocol error handling on an unknown wire format.
      window.postMessage({ type: "SPOILER_LOCK_DECODE_ERROR" }, location.origin);
      return buffer;
    }
    const items = decoded.elems.filter(e => e.content.trim()).map(e => ({
      id: String(e.index), text: e.content, video_time_sec: e.progressMs / 1000,
    }));
    if (!items.length) return buffer;
    const requestId = crypto.randomUUID();
    return new Promise(resolve => {
      const job = {
        strict: true, safe: new Set(), blocked: new Set(),
        finish(disabled) {
          if (!pending.delete(requestId)) return;
          clearTimeout(timer);
          const keep = new Set();
          let undecided = 0;
          for (const e of decoded.elems) {
            const id = String(e.index);
            const unknown = e.content.trim() && !job.safe.has(id) && !job.blocked.has(id);
            if (unknown) undecided++;
            if (disabled || (!job.blocked.has(id) && !(job.strict && unknown))) keep.add(e.index);
          }
          if (!disabled) window.postMessage({
            type: "SPOILER_LOCK_APPLIED", requestId, count: decoded.elems.length - keep.size,
            undecided, strict: job.strict,
          }, location.origin);
          if (keep.size === decoded.elems.length) {
            resolve(buffer);
          } else {
            const encoded = codec.encodeSegReply(decoded, keep);
            resolve(encoded.byteOffset === 0 && encoded.byteLength === encoded.buffer.byteLength
              ? encoded.buffer
              : encoded.slice().buffer);
          }
        },
      };
      const timer = setTimeout(() => job.finish(false), timeoutMs);
      pending.set(requestId, job);
      if (typeof onRegisterCancel === "function") {
        onRegisterCancel(() => {
          if (pending.delete(requestId)) {
            clearTimeout(timer);
            resolve(buffer);
          }
        });
      }
      // 若注册取消回调时已同步取消，不再向隔离世界发送无效请求。
      if (!pending.has(requestId)) return;
      window.postMessage({ type: "SPOILER_LOCK_FILTER_REQUEST", requestId, items }, location.origin);
    });
  }

  const origFetch = window.fetch.bind(window);
  window.fetch = async function (input, init) {
    const response = await origFetch(input, init);
    const reqUrl = input?.url || input;
    if (!response.ok || response.status === 204 || (!isSegment(reqUrl) && !isSegment(response.url))) {
      return response;
    }
    const signal = init && Object.prototype.hasOwnProperty.call(init, "signal")
      ? init.signal
      : input?.signal;
    if (signal?.aborted) throw makeAbortError(signal);
    const original = await response.clone().arrayBuffer();
    if (signal?.aborted) throw makeAbortError(signal);

    let cancelFilter = null;
    let abortedDuringFilter = false;
    const onAbort = () => {
      abortedDuringFilter = true;
      cancelFilter?.();
    };
    signal?.addEventListener?.("abort", onAbort, { once: true });
    let result;
    try {
      result = await filter(original, fn => {
        cancelFilter = fn;
        if (abortedDuringFilter) fn();
      });
    } finally {
      signal?.removeEventListener?.("abort", onAbort);
    }
    if (abortedDuringFilter || signal?.aborted) throw makeAbortError(signal);
    if (original === result) return response;
    const headers = new Headers(response.headers);
    headers.delete("content-length");
    headers.delete("content-encoding");
    return new Response(result, { status: response.status, statusText: response.statusText, headers });
  };

  // Install capture listeners before player code registers onload/onreadystatechange.
  // Hold DONE, load and loadend until the same filtered buffer is visible to all three.
  const NativeXHR = window.XMLHttpRequest;
  window.XMLHttpRequest = class extends NativeXHR {
    #segment = false;
    #held = null;
    #filtered;
    #generation = 0;
    #cancelFilter = null;

    constructor() {
      super();
      for (const type of ["readystatechange", "load", "loadend"]) {
        this.addEventListener(type, event => {
          if (!this.#segment || this.readyState !== 4 || this.status !== 200) return;
          if (this.#held) {
            event.stopImmediatePropagation();
            this.#held.push(event);
            return;
          }
          if (type !== "readystatechange" || !(super.response instanceof ArrayBuffer)) return;
          event.stopImmediatePropagation();
          this.#held = [event];
          const generation = this.#generation;
          filter(super.response, fn => {
            if (generation === this.#generation) this.#cancelFilter = fn;
            else fn();
          }).then(result => {
            if (generation !== this.#generation) return;
            this.#cancelFilter = null;
            this.#filtered = result;
            this.#segment = false;
            const events = this.#held;
            this.#held = null;
            for (const e of events) {
              if (generation !== this.#generation) break;
              this.dispatchEvent(e instanceof ProgressEvent ? new ProgressEvent(e.type, e) : new Event(e.type));
            }
          });
        }, true);
      }
    }

    open(method, url, ...args) {
      this.#generation++;
      this.#cancelFilter?.();
      this.#cancelFilter = null;
      this.#segment = args[0] !== false && isSegment(url);
      this.#held = null;
      this.#filtered = undefined;
      return super.open(method, url, ...args);
    }

    abort() {
      this.#generation++;
      this.#cancelFilter?.();
      this.#cancelFilter = null;
      this.#segment = false;
      this.#held = null;
      this.#filtered = undefined;
      return super.abort();
    }

    get response() {
      return this.#held ? null : this.#filtered ?? super.response;
    }
  };
})();
