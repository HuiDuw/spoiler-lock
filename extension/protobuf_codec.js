/**
 * B 站 seg.so (DmSegMobileReply) 零依赖无损 Protobuf 编解码器。
 *
 * 设计原理：
 *   DmSegMobileReply 仅解析外层 repeated field 1 (DanmakuElem)，
 *   对每条 DanmakuElem 保留原始二进制帧字节切片（rawBytes），仅只读解析其中的：
 *     - field 1 (varint): dmid
 *     - field 2 (varint): progress (毫秒)
 *     - field 7 (length-delimited UTF-8): content (弹幕正文)
 *   过滤掉被判定为剧透的节点后，其余保留弹幕直接拼接原始 rawBytes + 非 field 1 的外层字段，
 *   实现 100% 零字段丢失、兼容 B 站未来新增任何 Protobuf 字段！
 */
(function (root) {
  const textDecoder = new TextDecoder("utf-8");
  const textEncoder = new TextEncoder();

  function readVarint(bytes, offset) {
    let result = 0n;
    let shift = 0n;
    let pos = offset;
    while (pos < bytes.length) {
      const b = bytes[pos++];
      result |= BigInt(b & 0x7f) << shift;
      if ((b & 0x80) === 0) {
        return { value: result, nextOffset: pos };
      }
      shift += 7n;
      // 64 位无符号整数最多 10 字节；第 10 字节仅允许 0x00 或 0x01（禁止继续位或超出 uint64 上限）。
      if (shift === 63n && pos < bytes.length && bytes[pos] > 0x01) {
        throw new Error("Protobuf varint overflow");
      }
      if (shift > 63n) {
        throw new Error("Protobuf varint overflow");
      }
    }
    throw new Error("Unexpected EOF while reading varint");
  }

  function writeVarint(value) {
    let v = BigInt(value);
    if (v < 0n) {
      throw new RangeError("Protobuf varint cannot be negative");
    }
    const out = [];
    while (v >= 0x80n) {
      out.push(Number((v & 0x7fn) | 0x80n));
      v >>= 7n;
    }
    out.push(Number(v & 0x7fn));
    return new Uint8Array(out);
  }

  function readLengthDelimitedRange(bytes, offset) {
    const lenRes = readVarint(bytes, offset);
    if (lenRes.value < 0n || lenRes.value > BigInt(bytes.length - lenRes.nextOffset)) {
      throw new Error("Protobuf length exceeds buffer bounds");
    }
    const start = lenRes.nextOffset;
    const end = start + Number(lenRes.value);
    return { start, end };
  }

  function skipField(bytes, wireType, offset) {
    if (wireType === 0) {
      return readVarint(bytes, offset).nextOffset;
    }
    if (wireType === 1) {
      if (offset + 8 > bytes.length) {
        throw new Error("Unexpected EOF while skipping 64-bit field");
      }
      return offset + 8;
    }
    if (wireType === 2) {
      return readLengthDelimitedRange(bytes, offset).end;
    }
    if (wireType === 5) {
      if (offset + 4 > bytes.length) {
        throw new Error("Unexpected EOF while skipping 32-bit field");
      }
      return offset + 4;
    }
    throw new Error(`Unsupported wireType: ${wireType}`);
  }

  /**
   * 从单条 DanmakuElem 二进制切片中提取 id、progress 与 content 文本。
   */
  function parseDanmakuElem(elemBytes) {
    let pos = 0;
    let id = "";
    let progressMs = 0;
    let content = "";

    while (pos < elemBytes.length) {
      const tagRes = readVarint(elemBytes, pos);
      if (tagRes.value <= 0n || tagRes.value > 0xffffffffn) {
        throw new Error("Invalid protobuf tag");
      }
      const tag = Number(tagRes.value);
      pos = tagRes.nextOffset;
      const fieldNo = tag >>> 3;
      if (fieldNo === 0) {
        throw new Error("Invalid protobuf tag");
      }
      const wireType = tag & 0x07;

      if (wireType === 0) {
        const valRes = readVarint(elemBytes, pos);
        pos = valRes.nextOffset;
        if (fieldNo === 1) {
          id = valRes.value.toString();
        } else if (fieldNo === 2) {
          progressMs = valRes.value <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(valRes.value) : 0;
        }
      } else if (wireType === 2) {
        const { start, end } = readLengthDelimitedRange(elemBytes, pos);
        if (fieldNo === 7) {
          content = textDecoder.decode(elemBytes.subarray(start, end));
        }
        pos = end;
      } else {
        pos = skipField(elemBytes, wireType, pos);
      }
    }

    return { id, progressMs, content };
  }

  /**
   * 解码完整的 DmSegMobileReply 二进制响应包。
   * 返回 { elems: [...], extraChunks: [...] }，保留每条完整 tag+len+payload 切片。
   */
  function decodeSegReply(buffer) {
    const bytes = buffer instanceof Uint8Array
      ? buffer
      : ArrayBuffer.isView(buffer)
        ? new Uint8Array(buffer.buffer, buffer.byteOffset, buffer.byteLength)
        : new Uint8Array(buffer);
    const elems = [];
    const extraChunks = [];
    let pos = 0;

    while (pos < bytes.length) {
      const fieldStart = pos;
      const tagRes = readVarint(bytes, pos);
      if (tagRes.value <= 0n || tagRes.value > 0xffffffffn) {
        throw new Error("Invalid protobuf tag");
      }
      const tag = Number(tagRes.value);
      pos = tagRes.nextOffset;
      const fieldNo = tag >>> 3;
      if (fieldNo === 0) {
        throw new Error("Invalid protobuf tag");
      }
      const wireType = tag & 0x07;

      if (fieldNo === 1 && wireType === 2) {
        const { start: payloadStart, end: payloadEnd } = readLengthDelimitedRange(bytes, pos);
        const elemPayload = bytes.subarray(payloadStart, payloadEnd);
        const parsed = parseDanmakuElem(elemPayload);
        elems.push({
          index: elems.length,
          id: parsed.id || `seg_${elems.length}`,
          progressMs: parsed.progressMs,
          content: parsed.content,
          rawFieldBytes: bytes.subarray(fieldStart, payloadEnd),
        });
        pos = payloadEnd;
      } else {
        const nextPos = skipField(bytes, wireType, pos);
        extraChunks.push(bytes.subarray(fieldStart, nextPos));
        pos = nextPos;
      }
    }

    return { elems, extraChunks };
  }

  /**
   * 根据过滤函数无损重编码 DmSegMobileReply 二进制流。
   */
  function encodeSegReply(decoded, keepIndicesSet) {
    const chunks = [];
    let totalLen = 0;

    for (const elem of decoded.elems) {
      if (keepIndicesSet.has(elem.index)) {
        chunks.push(elem.rawFieldBytes);
        totalLen += elem.rawFieldBytes.length;
      }
    }
    for (const extra of decoded.extraChunks) {
      chunks.push(extra);
      totalLen += extra.length;
    }

    const merged = new Uint8Array(totalLen);
    let offset = 0;
    for (const chunk of chunks) {
      merged.set(chunk, offset);
      offset += chunk.length;
    }
    return merged;
  }

  /**
   * 辅助编码器（用于测试与本地构造标准 DmSegMobileReply 样本）。
   */
  function buildTestSegReply(items) {
    const fieldChunks = [];
    let totalLen = 0;

    items.forEach((item, idx) => {
      const innerParts = [];
      // field 1: id (varint, tag = (1<<3)|0 = 0x08)
      const idBytes = writeVarint(BigInt(item.id ?? idx + 1));
      innerParts.push(new Uint8Array([0x08]), idBytes);
      // field 2: progress (varint, tag = (2<<3)|0 = 0x10)
      const progBytes = writeVarint(BigInt(item.progressMs ?? 1000));
      innerParts.push(new Uint8Array([0x10]), progBytes);
      // field 7: content (len-delimited, tag = (7<<3)|2 = 0x3a)
      const textBytes = textEncoder.encode(item.content || "");
      const textLenBytes = writeVarint(BigInt(textBytes.length));
      innerParts.push(new Uint8Array([0x3a]), textLenBytes, textBytes);

      const innerLen = innerParts.reduce((s, p) => s + p.length, 0);
      const outerLenBytes = writeVarint(BigInt(innerLen));
      // outer field 1 (tag = (1<<3)|2 = 0x0a)
      const outerHead = new Uint8Array([0x0a]);
      fieldChunks.push(outerHead, outerLenBytes, ...innerParts);
      totalLen += outerHead.length + outerLenBytes.length + innerLen;
    });

    const out = new Uint8Array(totalLen);
    let offset = 0;
    for (const c of fieldChunks) {
      out.set(c, offset);
      offset += c.length;
    }
    return out;
  }

  const api = {
    decodeSegReply,
    encodeSegReply,
    buildTestSegReply,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  root.SpoilerLockCodec = api;
})(typeof globalThis !== "undefined" ? globalThis : window);
