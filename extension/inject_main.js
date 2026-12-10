/**
 * SpoilerLock 页面主世界（MAIN world）注入脚本：
 * 在 B 站播放器渲染之前拦截 /x/v2/dm/web/seg.so 弹幕二进制响应，
 * 实现 0 帧闪烁且通吃 CSS3 与 Canvas/WebGL 弹幕的防剧透过滤。
 */
(function () {
  if (window.__spoilerLockInjected) return;
  window.__spoilerLockInjected = true;

  const FILTER_TIMEOUT_MS = 900;
  const origFetch = window.fetch.bind(window);
  const pendingRequests = new Map();

  window.addEventListener("message", (event) => {
    if (event.source !== window || !event.data) return;
    if (event.data.type !== "SPOILER_LOCK_FILTER_RESULT") return;
    const { requestId, blockedIds, ok } = event.data;
    const resolver = pendingRequests.get(requestId);
    if (resolver) {
      pendingRequests.delete(requestId);
      resolver({ ok: Boolean(ok), blockedIds: new Set(blockedIds || []) });
    }
  });

  function requestFilterFromContentScript(items) {
    return new Promise((resolve) => {
      const requestId = `sl_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
      const timer = setTimeout(() => {
        if (pendingRequests.has(requestId)) {
          pendingRequests.delete(requestId);
          resolve({ ok: false, blockedIds: new Set() });
        }
      }, FILTER_TIMEOUT_MS);

      pendingRequests.set(requestId, (result) => {
        clearTimeout(timer);
        resolve(result);
      });

      window.postMessage(
        {
          type: "SPOILER_LOCK_FILTER_REQUEST",
          requestId,
          items,
        },
        "*"
      );
    });
  }

  window.fetch = async function (input, init) {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    const response = await origFetch(input, init);

    if (!url.includes("/x/v2/dm/web/seg.so") || !window.SpoilerLockCodec) {
      return response;
    }

    try {
      const clone = response.clone();
      const buffer = await clone.arrayBuffer();
      const filteredBytes = await filterProtobufBuffer(buffer);
      if (!filteredBytes) {
        return response;
      }

      const newHeaders = new Headers(response.headers);
      newHeaders.delete("content-length");

      return new Response(filteredBytes, {
        status: response.status,
        statusText: response.statusText,
        headers: newHeaders,
      });
    } catch (_err) {
      // 解析或通信异常时静默放行原响应，确保绝不影响正常看番
      return response;
    }
  };

  async function filterProtobufBuffer(buffer) {
    if (!window.SpoilerLockCodec) return null;
    const decoded = window.SpoilerLockCodec.decodeSegReply(buffer);
    if (!decoded.elems.length) return null;

    const payloadItems = decoded.elems
      .filter((e) => e.content && e.content.trim().length > 0)
      .map((e) => ({
        id: String(e.index),
        text: e.content,
        video_time_sec: e.progressMs / 1000,
      }));
    if (!payloadItems.length) return null;

    const filterRes = await requestFilterFromContentScript(payloadItems);
    if (!filterRes.ok || filterRes.blockedIds.size === 0) return null;

    const keepIndices = new Set();
    for (const elem of decoded.elems) {
      if (!filterRes.blockedIds.has(String(elem.index))) {
        keepIndices.add(elem.index);
      }
    }
    return window.SpoilerLockCodec.encodeSegReply(decoded, keepIndices);
  }

  // 兼容 B 站部分旧版或降级播放器通过 XMLHttpRequest 拉取 seg.so 的路径
  const origXhrOpen = XMLHttpRequest.prototype.open;
  const origXhrSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__slUrl = typeof url === "string" ? url : String(url || "");
    return origXhrOpen.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function () {
    if (this.__slUrl && this.__slUrl.includes("/x/v2/dm/web/seg.so")) {
      const xhr = this;
      const origOnReady = xhr.onreadystatechange;
      xhr.addEventListener("readystatechange", async function () {
        if (xhr.readyState !== 4 || xhr.status !== 200 || xhr.__slProcessed) return;
        if (!(xhr.response instanceof ArrayBuffer)) return;
        xhr.__slProcessed = true;
        try {
          const filteredBytes = await filterProtobufBuffer(xhr.response);
          if (filteredBytes) {
            Object.defineProperty(xhr, "response", {
              configurable: true,
              get: () => filteredBytes.buffer,
            });
          }
        } catch (_e) {
          // 异常时保留原 response
        }
        if (typeof origOnReady === "function") {
          origOnReady.apply(xhr, arguments);
        }
      });
    }
    return origXhrSend.apply(this, arguments);
  };
})();
