import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, "..");
const ICONS_DIR = path.join(ROOT, "src-tauri", "icons");
const ASSETS_DIR = path.join(ROOT, "src-tauri", "assets");

const CRC_TABLE = new Uint32Array(256);
for (let n = 0; n < 256; n += 1) {
  let c = n;
  for (let k = 0; k < 8; k += 1) {
    c = (c & 1) !== 0 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  }
  CRC_TABLE[n] = c >>> 0;
}

function crc32(buffer) {
  let crc = 0xffffffff;
  for (let i = 0; i < buffer.length; i += 1) {
    crc = CRC_TABLE[(crc ^ buffer[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function pngChunk(type, data) {
  const typeBytes = Buffer.from(type, "ascii");
  const len = Buffer.alloc(4);
  len.writeUInt32BE(data.length, 0);
  const crcInput = Buffer.concat([typeBytes, data]);
  const crcBuf = Buffer.alloc(4);
  crcBuf.writeUInt32BE(crc32(crcInput), 0);
  return Buffer.concat([len, typeBytes, data, crcBuf]);
}

function encodePng(width, height, rgba) {
  const stride = width * 4;
  const raw = Buffer.alloc((stride + 1) * height);
  for (let y = 0; y < height; y += 1) {
    const rowStart = y * (stride + 1);
    raw[rowStart] = 0;
    rgba.copy(raw, rowStart + 1, y * stride, (y + 1) * stride);
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8;
  ihdr[9] = 6;
  ihdr[10] = 0;
  ihdr[11] = 0;
  ihdr[12] = 0;

  const compressed = zlib.deflateSync(raw, { level: 9 });
  const signature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
  return Buffer.concat([
    signature,
    pngChunk("IHDR", ihdr),
    pngChunk("IDAT", compressed),
    pngChunk("IEND", Buffer.alloc(0)),
  ]);
}

function encodeIcoBmpEntry(width, height, rgba) {
  const pixelBytes = width * height * 4;
  const maskRowStride = Math.ceil(width / 32) * 4;
  const maskBytes = maskRowStride * height;
  const header = Buffer.alloc(40);
  header.writeUInt32LE(40, 0);
  header.writeInt32LE(width, 4);
  header.writeInt32LE(height * 2, 8);
  header.writeUInt16LE(1, 12);
  header.writeUInt16LE(32, 14);
  header.writeUInt32LE(0, 16);
  header.writeUInt32LE(pixelBytes + maskBytes, 20);

  const bgra = Buffer.alloc(pixelBytes);
  const mask = Buffer.alloc(maskBytes);
  for (let y = 0; y < height; y += 1) {
    const srcY = height - 1 - y;
    for (let x = 0; x < width; x += 1) {
      const srcIdx = (srcY * width + x) * 4;
      const dstIdx = (y * width + x) * 4;
      const r = rgba[srcIdx];
      const g = rgba[srcIdx + 1];
      const b = rgba[srcIdx + 2];
      const a = rgba[srcIdx + 3];
      bgra[dstIdx] = b;
      bgra[dstIdx + 1] = g;
      bgra[dstIdx + 2] = r;
      bgra[dstIdx + 3] = a;
      if (a < 128) {
        const byteOffset = y * maskRowStride + (x >> 3);
        mask[byteOffset] |= 0x80 >> (x & 7);
      }
    }
  }
  return Buffer.concat([header, bgra, mask]);
}

function encodeIco(frames) {
  const header = Buffer.alloc(6);
  header.writeUInt16LE(0, 0);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(frames.length, 4);

  const entries = [];
  const payloads = [];
  let offset = 6 + frames.length * 16;

  for (const frame of frames) {
    const payload = frame.usePng
      ? encodePng(frame.size, frame.size, frame.rgba)
      : encodeIcoBmpEntry(frame.size, frame.size, frame.rgba);
    const entry = Buffer.alloc(16);
    entry[0] = frame.size >= 256 ? 0 : frame.size;
    entry[1] = frame.size >= 256 ? 0 : frame.size;
    entry[2] = 0;
    entry[3] = 0;
    entry.writeUInt16LE(1, 4);
    entry.writeUInt16LE(32, 6);
    entry.writeUInt32LE(payload.length, 8);
    entry.writeUInt32LE(offset, 12);
    entries.push(entry);
    payloads.push(payload);
    offset += payload.length;
  }

  return Buffer.concat([header, ...entries, ...payloads]);
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function smoothstep(edge0, edge1, x) {
  const t = clamp((x - edge0) / (edge1 - edge0), 0, 1);
  return t * t * (3 - 2 * t);
}

function mix(a, b, t) {
  return a + (b - a) * t;
}

function blendPixel(buf, width, height, x, y, r, g, b, alpha) {
  if (x < 0 || y < 0 || x >= width || y >= height || alpha <= 0) {
    return;
  }
  const idx = (y * width + x) * 4;
  const srcA = clamp(alpha, 0, 1);
  const dstA = buf[idx + 3] / 255;
  const outA = srcA + dstA * (1 - srcA);
  if (outA <= 0) {
    return;
  }
  buf[idx] = Math.round((r * srcA + buf[idx] * dstA * (1 - srcA)) / outA);
  buf[idx + 1] = Math.round((g * srcA + buf[idx + 1] * dstA * (1 - srcA)) / outA);
  buf[idx + 2] = Math.round((b * srcA + buf[idx + 2] * dstA * (1 - srcA)) / outA);
  buf[idx + 3] = Math.round(outA * 255);
}

function sdRoundedBox(px, py, bx, by, r) {
  const qx = Math.abs(px) - bx + r;
  const qy = Math.abs(py) - by + r;
  const outside = Math.hypot(Math.max(qx, 0), Math.max(qy, 0));
  const inside = Math.min(Math.max(qx, qy), 0);
  return outside + inside - r;
}

function sdSegment(px, py, ax, ay, bx, by) {
  const pax = px - ax;
  const pay = py - ay;
  const bax = bx - ax;
  const bay = by - ay;
  const denom = bax * bax + bay * bay;
  const h = denom > 0 ? clamp((pax * bax + pay * bay) / denom, 0, 1) : 0;
  return Math.hypot(pax - bax * h, pay - bay * h);
}

function sdTriangle(px, py, ax, ay, bx, by, cx, cy) {
  const e0x = bx - ax;
  const e0y = by - ay;
  const e1x = cx - bx;
  const e1y = cy - by;
  const e2x = ax - cx;
  const e2y = ay - cy;

  const v0x = px - ax;
  const v0y = py - ay;
  const v1x = px - bx;
  const v1y = py - by;
  const v2x = px - cx;
  const v2y = py - cy;

  const pq0x = v0x - e0x * clamp((v0x * e0x + v0y * e0y) / (e0x * e0x + e0y * e0y), 0, 1);
  const pq0y = v0y - e0y * clamp((v0x * e0x + v0y * e0y) / (e0x * e0x + e0y * e0y), 0, 1);
  const pq1x = v1x - e1x * clamp((v1x * e1x + v1y * e1y) / (e1x * e1x + e1y * e1y), 0, 1);
  const pq1y = v1y - e1y * clamp((v1x * e1x + v1y * e1y) / (e1x * e1x + e1y * e1y), 0, 1);
  const pq2x = v2x - e2x * clamp((v2x * e2x + v2y * e2y) / (e2x * e2x + e2y * e2y), 0, 1);
  const pq2y = v2y - e2y * clamp((v2x * e2x + v2y * e2y) / (e2x * e2x + e2y * e2y), 0, 1);

  const s = Math.sign(e0x * e2y - e0y * e2x);
  const d0 = pq0x * pq0x + pq0y * pq0y;
  const d1 = pq1x * pq1x + pq1y * pq1y;
  const d2 = pq2x * pq2x + pq2y * pq2y;
  const s0 = s * (v0x * e0y - v0y * e0x);
  const s1 = s * (v1x * e1y - v1y * e1x);
  const s2 = s * (v2x * e2y - v2y * e2x);
  const dist = Math.sqrt(Math.min(d0, d1, d2));
  const sign = Math.min(s0, s1, s2) >= 0 ? -1 : 1;
  return dist * sign;
}

function renderAppIcon(size) {
  const buf = Buffer.alloc(size * size * 4);
  const aa = 1.5 / size;

  for (let y = 0; y < size; y += 1) {
    const ny = (y + 0.5) / size;
    const py = ny - 0.5;
    for (let x = 0; x < size; x += 1) {
      const nx = (x + 0.5) / size;
      const px = nx - 0.5;

      const dOuter = sdRoundedBox(px, py, 0.45, 0.45, 0.115);
      const outerAlpha = 1 - smoothstep(-aa, aa, dOuter);
      if (outerAlpha <= 0) {
        continue;
      }

      const bgGrad = clamp((nx * 0.45 + ny * 0.55), 0, 1);
      let r = mix(17, 10, bgGrad);
      let g = mix(22, 13, bgGrad);
      let b = mix(34, 21, bgGrad);

      const emeraldDist = Math.hypot(nx - 0.24, ny - 0.24);
      const emeraldGlow = Math.exp(-emeraldDist * emeraldDist * 7.5) * 0.52;
      r = mix(r, 16, emeraldGlow);
      g = mix(g, 185, emeraldGlow);
      b = mix(b, 129, emeraldGlow);

      const orangeDist = Math.hypot(nx - 0.78, ny - 0.76);
      const orangeGlow = Math.exp(-orangeDist * orangeDist * 6.5) * 0.55;
      r = mix(r, 255, orangeGlow);
      g = mix(g, 107, orangeGlow);
      b = mix(b, 53, orangeGlow);

      const rim = 1 - smoothstep(0.0, 0.014, Math.abs(dOuter + 0.008));
      const rimMix = clamp((nx + (1 - ny)) * 0.5, 0, 1);
      const rimR = mix(16, 255, rimMix);
      const rimG = mix(185, 118, rimMix);
      const rimB = mix(129, 64, rimMix);
      r = mix(r, rimR, rim * 0.48);
      g = mix(g, rimG, rim * 0.48);
      b = mix(b, rimB, rim * 0.48);

      const dScreen = sdRoundedBox(px, py + 0.02, 0.31, 0.225, 0.065);
      const screenFill = 1 - smoothstep(-aa, aa, dScreen);
      if (screenFill > 0) {
        r = mix(r, 24, screenFill * 0.86);
        g = mix(g, 29, screenFill * 0.86);
        b = mix(b, 44, screenFill * 0.86);
      }

      const screenBorder = 1 - smoothstep(-aa, aa, Math.abs(dScreen) - 0.016);
      if (screenBorder > 0) {
        const borderT = clamp((nx - 0.18) / 0.64, 0, 1);
        r = mix(r, mix(20, 255, borderT), screenBorder * 0.92);
        g = mix(g, mix(210, 107, borderT), screenBorder * 0.92);
        b = mix(b, mix(150, 53, borderT), screenBorder * 0.92);
      }

      const dTri = sdTriangle(px, py + 0.02, -0.075, -0.105, -0.075, 0.105, 0.125, 0.0);
      const triGlow = Math.exp(-Math.max(dTri, 0) * 18) * 0.35;
      r = mix(r, 255, triGlow);
      g = mix(g, 118, triGlow);
      b = mix(b, 64, triGlow);
      const triFill = 1 - smoothstep(-aa, aa, dTri);
      if (triFill > 0) {
        const triT = clamp((ny - 0.36) / 0.28, 0, 1);
        r = mix(r, mix(255, 255, triT), triFill);
        g = mix(g, mix(142, 92, triT), triFill);
        b = mix(b, mix(72, 46, triT), triFill);
      }

      const barY = 0.295;
      const bar1 = sdRoundedBox(px + 0.165, py - barY, 0.065, 0.017, 0.016);
      const bar2 = sdRoundedBox(px + 0.005, py - barY, 0.055, 0.017, 0.016);
      const bar3 = sdRoundedBox(px - 0.155, py - barY, 0.065, 0.017, 0.016);

      const b1Fill = 1 - smoothstep(-aa, aa, bar1);
      const b2Fill = 1 - smoothstep(-aa, aa, bar2);
      const b3Fill = 1 - smoothstep(-aa, aa, bar3);

      if (b1Fill > 0) {
        r = mix(r, 52, b1Fill);
        g = mix(g, 211, b1Fill);
        b = mix(b, 153, b1Fill);
      }
      if (b2Fill > 0) {
        r = mix(r, 251, b2Fill);
        g = mix(g, 191, b2Fill);
        b = mix(b, 36, b2Fill);
      }
      if (b3Fill > 0) {
        r = mix(r, 255, b3Fill);
        g = mix(g, 107, b3Fill);
        b = mix(b, 53, b3Fill);
      }

      const idx = (y * size + x) * 4;
      buf[idx] = clamp(Math.round(r), 0, 255);
      buf[idx + 1] = clamp(Math.round(g), 0, 255);
      buf[idx + 2] = clamp(Math.round(b), 0, 255);
      buf[idx + 3] = clamp(Math.round(outerAlpha * 255), 0, 255);
    }
  }
  return buf;
}

const VECTOR_FONT = {
  A: {
    w: 0.68,
    segs: [
      [0.06, 1.0, 0.34, 0.0],
      [0.34, 0.0, 0.62, 1.0],
      [0.16, 0.68, 0.52, 0.68],
    ],
  },
  D: {
    w: 0.68,
    segs: [
      [0.08, 0.0, 0.08, 1.0],
      [0.08, 0.0, 0.36, 0.0],
      [0.36, 0.0, 0.54, 0.14],
      [0.54, 0.14, 0.60, 0.50],
      [0.60, 0.50, 0.54, 0.86],
      [0.54, 0.86, 0.36, 1.0],
      [0.36, 1.0, 0.08, 1.0],
    ],
  },
  P: {
    w: 0.60,
    segs: [
      [0.08, 0.0, 0.08, 1.0],
      [0.08, 0.0, 0.38, 0.0],
      [0.38, 0.0, 0.52, 0.12],
      [0.52, 0.12, 0.52, 0.40],
      [0.52, 0.40, 0.38, 0.52],
      [0.38, 0.52, 0.08, 0.52],
    ],
  },
  S: {
    w: 0.60,
    segs: [
      [0.52, 0.14, 0.40, 0.02],
      [0.40, 0.02, 0.18, 0.02],
      [0.18, 0.02, 0.08, 0.16],
      [0.08, 0.16, 0.10, 0.36],
      [0.10, 0.36, 0.24, 0.46],
      [0.24, 0.46, 0.44, 0.54],
      [0.44, 0.54, 0.54, 0.70],
      [0.54, 0.70, 0.50, 0.88],
      [0.50, 0.88, 0.36, 0.99],
      [0.36, 0.99, 0.16, 0.99],
      [0.16, 0.99, 0.06, 0.86],
    ],
  },
  a: {
    w: 0.54,
    segs: [
      [0.10, 0.42, 0.22, 0.32],
      [0.22, 0.32, 0.38, 0.32],
      [0.38, 0.32, 0.46, 0.44],
      [0.46, 0.44, 0.46, 1.0],
      [0.46, 0.62, 0.22, 0.62],
      [0.22, 0.62, 0.08, 0.74],
      [0.08, 0.74, 0.08, 0.88],
      [0.08, 0.88, 0.20, 1.0],
      [0.20, 1.0, 0.38, 1.0],
      [0.38, 1.0, 0.46, 0.90],
    ],
  },
  c: {
    w: 0.50,
    segs: [
      [0.44, 0.44, 0.34, 0.32],
      [0.34, 0.32, 0.18, 0.32],
      [0.18, 0.32, 0.08, 0.48],
      [0.08, 0.48, 0.08, 0.84],
      [0.08, 0.84, 0.18, 1.0],
      [0.18, 1.0, 0.34, 1.0],
      [0.34, 1.0, 0.44, 0.88],
    ],
  },
  e: {
    w: 0.54,
    segs: [
      [0.08, 0.66, 0.46, 0.66],
      [0.46, 0.66, 0.46, 0.48],
      [0.46, 0.48, 0.36, 0.32],
      [0.36, 0.32, 0.18, 0.32],
      [0.18, 0.32, 0.08, 0.48],
      [0.08, 0.48, 0.08, 0.84],
      [0.08, 0.84, 0.18, 1.0],
      [0.18, 1.0, 0.36, 1.0],
      [0.36, 1.0, 0.45, 0.90],
    ],
  },
  g: {
    w: 0.54,
    segs: [
      [0.46, 0.32, 0.46, 1.18],
      [0.46, 1.18, 0.34, 1.30],
      [0.34, 1.30, 0.16, 1.30],
      [0.16, 1.30, 0.08, 1.22],
      [0.46, 0.46, 0.34, 0.32],
      [0.34, 0.32, 0.18, 0.32],
      [0.18, 0.32, 0.08, 0.48],
      [0.08, 0.48, 0.08, 0.82],
      [0.08, 0.82, 0.18, 0.98],
      [0.18, 0.98, 0.34, 0.98],
      [0.34, 0.98, 0.46, 0.84],
    ],
  },
  i: {
    w: 0.22,
    segs: [
      [0.11, 0.32, 0.11, 1.0],
      [0.11, 0.08, 0.11, 0.12],
    ],
  },
  l: {
    w: 0.22,
    segs: [[0.11, 0.0, 0.11, 1.0]],
  },
  m: {
    w: 0.78,
    segs: [
      [0.08, 0.32, 0.08, 1.0],
      [0.08, 0.46, 0.18, 0.32],
      [0.18, 0.32, 0.30, 0.32],
      [0.30, 0.32, 0.39, 0.44],
      [0.39, 0.44, 0.39, 1.0],
      [0.39, 0.46, 0.49, 0.32],
      [0.49, 0.32, 0.61, 0.32],
      [0.61, 0.32, 0.70, 0.44],
      [0.70, 0.44, 0.70, 1.0],
    ],
  },
  n: {
    w: 0.52,
    segs: [
      [0.08, 0.32, 0.08, 1.0],
      [0.08, 0.48, 0.20, 0.32],
      [0.20, 0.32, 0.34, 0.32],
      [0.34, 0.32, 0.44, 0.46],
      [0.44, 0.46, 0.44, 1.0],
    ],
  },
  o: {
    w: 0.54,
    segs: [
      [0.27, 0.32, 0.40, 0.38],
      [0.40, 0.38, 0.46, 0.54],
      [0.46, 0.54, 0.46, 0.78],
      [0.46, 0.78, 0.40, 0.94],
      [0.40, 0.94, 0.27, 1.0],
      [0.27, 1.0, 0.14, 0.94],
      [0.14, 0.94, 0.08, 0.78],
      [0.08, 0.78, 0.08, 0.54],
      [0.08, 0.54, 0.14, 0.38],
      [0.14, 0.38, 0.27, 0.32],
    ],
  },
  p: {
    w: 0.54,
    segs: [
      [0.08, 0.32, 0.08, 1.32],
      [0.08, 0.46, 0.20, 0.32],
      [0.20, 0.32, 0.36, 0.32],
      [0.36, 0.32, 0.46, 0.48],
      [0.46, 0.48, 0.46, 0.84],
      [0.46, 0.84, 0.36, 1.0],
      [0.36, 1.0, 0.20, 1.0],
      [0.20, 1.0, 0.08, 0.86],
    ],
  },
  r: {
    w: 0.38,
    segs: [
      [0.08, 0.32, 0.08, 1.0],
      [0.08, 0.50, 0.18, 0.34],
      [0.18, 0.34, 0.32, 0.34],
    ],
  },
  s: {
    w: 0.48,
    segs: [
      [0.40, 0.42, 0.32, 0.32],
      [0.32, 0.32, 0.16, 0.32],
      [0.16, 0.32, 0.08, 0.44],
      [0.08, 0.44, 0.12, 0.58],
      [0.12, 0.58, 0.36, 0.68],
      [0.36, 0.68, 0.42, 0.84],
      [0.42, 0.84, 0.34, 0.99],
      [0.34, 0.99, 0.16, 0.99],
      [0.16, 0.99, 0.08, 0.88],
    ],
  },
  t: {
    w: 0.38,
    segs: [
      [0.18, 0.10, 0.18, 0.88],
      [0.18, 0.88, 0.26, 0.99],
      [0.26, 0.99, 0.35, 0.99],
      [0.06, 0.34, 0.32, 0.34],
    ],
  },
  y: {
    w: 0.52,
    segs: [
      [0.08, 0.32, 0.26, 0.98],
      [0.44, 0.32, 0.20, 1.30],
      [0.20, 1.30, 0.08, 1.32],
    ],
  },
  " ": { w: 0.34, segs: [] },
};

function drawVectorText(buf, width, height, text, centerX, topY, fontSize, strokeW, color, alpha) {
  const tracking = 0.11 * fontSize;
  const glyphs = [...text].map((ch) => VECTOR_FONT[ch] ?? VECTOR_FONT[" "]);
  const totalW =
    glyphs.reduce((acc, g) => acc + g.w * fontSize, 0) +
    Math.max(0, glyphs.length - 1) * tracking;
  let cursorX = centerX - totalW / 2;

  const segments = [];
  for (const glyph of glyphs) {
    for (const [x1, y1, x2, y2] of glyph.segs) {
      segments.push([
        cursorX + x1 * fontSize,
        topY + y1 * fontSize,
        cursorX + x2 * fontSize,
        topY + y2 * fontSize,
      ]);
    }
    cursorX += glyph.w * fontSize + tracking;
  }

  const minX = Math.max(0, Math.floor(centerX - totalW / 2 - strokeW - 4));
  const maxX = Math.min(width - 1, Math.ceil(centerX + totalW / 2 + strokeW + 4));
  const minY = Math.max(0, Math.floor(topY - strokeW - 4));
  const maxY = Math.min(height - 1, Math.ceil(topY + fontSize * 1.42 + strokeW + 4));

  for (let y = minY; y <= maxY; y += 1) {
    for (let x = minX; x <= maxX; x += 1) {
      let minDist = 1e9;
      for (let i = 0; i < segments.length; i += 1) {
        const seg = segments[i];
        if (x < Math.min(seg[0], seg[2]) - strokeW - 3 || x > Math.max(seg[0], seg[2]) + strokeW + 3) {
          continue;
        }
        const d = sdSegment(x, y, seg[0], seg[1], seg[2], seg[3]);
        if (d < minDist) {
          minDist = d;
        }
      }
      const coverage = 1 - smoothstep(strokeW - 0.85, strokeW + 0.85, minDist);
      if (coverage > 0.004) {
        blendPixel(buf, width, height, x, y, color[0], color[1], color[2], coverage * alpha);
      }
    }
  }
}

function renderDmgBackground(width, height) {
  const buf = Buffer.alloc(width * height * 4);

  for (let y = 0; y < height; y += 1) {
    const ny = y / height;
    for (let x = 0; x < width; x += 1) {
      const nx = x / width;
      const baseT = clamp(ny * 0.75 + nx * 0.25, 0, 1);
      let r = mix(15, 8, baseT);
      let g = mix(20, 11, baseT);
      let b = mix(32, 18, baseT);

      const leftGlow = Math.exp(-(((x - 360) / 260) ** 2 + ((y - 380) / 260) ** 2)) * 0.24;
      r = mix(r, 16, leftGlow);
      g = mix(g, 185, leftGlow);
      b = mix(b, 129, leftGlow);

      const rightGlow = Math.exp(-(((x - 960) / 260) ** 2 + ((y - 380) / 260) ** 2)) * 0.22;
      r = mix(r, 255, rightGlow);
      g = mix(g, 107, rightGlow);
      b = mix(b, 53, rightGlow);

      const gridX = x % 44 === 0 ? 1 : 0;
      const gridY = y % 44 === 0 ? 1 : 0;
      if (gridX || gridY) {
        r = mix(r, 255, 0.022);
        g = mix(g, 255, 0.022);
        b = mix(b, 255, 0.022);
      }

      const leftCard = sdRoundedBox(x - 360, y - 380, 130, 130, 34);
      const rightCard = sdRoundedBox(x - 960, y - 380, 130, 130, 34);
      const leftFill = 1 - smoothstep(-1.5, 1.5, leftCard);
      const rightFill = 1 - smoothstep(-1.5, 1.5, rightCard);
      const leftRing = 1 - smoothstep(-1.2, 1.2, Math.abs(leftCard) - 1.4);
      const rightRing = 1 - smoothstep(-1.2, 1.2, Math.abs(rightCard) - 1.4);

      if (leftFill > 0) {
        r = mix(r, 255, leftFill * 0.032);
        g = mix(g, 255, leftFill * 0.032);
        b = mix(b, 255, leftFill * 0.032);
      }
      if (rightFill > 0) {
        r = mix(r, 255, rightFill * 0.032);
        g = mix(g, 255, rightFill * 0.032);
        b = mix(b, 255, rightFill * 0.032);
      }
      if (leftRing > 0) {
        r = mix(r, 52, leftRing * 0.35);
        g = mix(g, 211, leftRing * 0.35);
        b = mix(b, 153, leftRing * 0.35);
      }
      if (rightRing > 0) {
        r = mix(r, 255, rightRing * 0.35);
        g = mix(g, 132, rightRing * 0.35);
        b = mix(b, 80, rightRing * 0.35);
      }

      const idx = (y * width + x) * 4;
      buf[idx] = clamp(Math.round(r), 0, 255);
      buf[idx + 1] = clamp(Math.round(g), 0, 255);
      buf[idx + 2] = clamp(Math.round(b), 0, 255);
      buf[idx + 3] = 255;
    }
  }

  const p0 = { x: 515, y: 392 };
  const p1 = { x: 660, y: 312 };
  const p2 = { x: 798, y: 380 };
  const steps = 64;
  const curvePts = [];
  for (let i = 0; i <= steps; i += 1) {
    const t = i / steps;
    const inv = 1 - t;
    curvePts.push({
      x: inv * inv * p0.x + 2 * inv * t * p1.x + t * t * p2.x,
      y: inv * inv * p0.y + 2 * inv * t * p1.y + t * t * p2.y,
      t,
    });
  }

  for (let y = 290; y <= 450; y += 1) {
    for (let x = 490; x <= 845; x += 1) {
      let minDist = 1e9;
      let bestT = 0;
      for (let i = 0; i < curvePts.length - 1; i += 1) {
        const a = curvePts[i];
        const b = curvePts[i + 1];
        const d = sdSegment(x, y, a.x, a.y, b.x, b.y);
        if (d < minDist) {
          minDist = d;
          bestT = a.t;
        }
      }
      const headA = sdSegment(x, y, 798, 380, 766, 354);
      const headB = sdSegment(x, y, 798, 380, 764, 404);
      const headDist = Math.min(headA, headB);
      if (headDist < minDist) {
        minDist = headDist;
        bestT = 1;
      }

      const glow = Math.exp(-minDist * 0.085) * 0.28;
      const stroke = 1 - smoothstep(2.8, 5.2, minDist);
      const cr = mix(52, 255, bestT);
      const cg = mix(211, 118, bestT);
      const cb = mix(153, 64, bestT);

      if (glow > 0.005) {
        blendPixel(buf, width, height, x, y, cr, cg, cb, glow);
      }
      if (stroke > 0.005) {
        blendPixel(buf, width, height, x, y, cr, cg, cb, stroke * 0.95);
      }
    }
  }

  drawVectorText(
    buf,
    width,
    height,
    "Drag PinyinStream to Applications",
    width / 2,
    112,
    38,
    2.45,
    [238, 244, 252],
    0.92,
  );

  return buf;
}

fs.mkdirSync(ICONS_DIR, { recursive: true });
fs.mkdirSync(ASSETS_DIR, { recursive: true });

const rgba32 = renderAppIcon(32);
const rgba48 = renderAppIcon(48);
const rgba128 = renderAppIcon(128);
const rgba256 = renderAppIcon(256);
const rgba512 = renderAppIcon(512);

fs.writeFileSync(path.join(ICONS_DIR, "32x32.png"), encodePng(32, 32, rgba32));
fs.writeFileSync(path.join(ICONS_DIR, "128x128.png"), encodePng(128, 128, rgba128));
fs.writeFileSync(path.join(ICONS_DIR, "128x128@2x.png"), encodePng(256, 256, rgba256));
fs.writeFileSync(path.join(ICONS_DIR, "icon.png"), encodePng(512, 512, rgba512));
fs.writeFileSync(
  path.join(ICONS_DIR, "icon.ico"),
  encodeIco([
    { size: 32, rgba: rgba32, usePng: false },
    { size: 48, rgba: rgba48, usePng: false },
    { size: 128, rgba: rgba128, usePng: false },
    { size: 256, rgba: rgba256, usePng: true },
  ]),
);

const dmgBg = renderDmgBackground(1320, 800);
fs.writeFileSync(path.join(ASSETS_DIR, "dmg-background.png"), encodePng(1320, 800, dmgBg));

console.log("Generated PinyinStream icons and Retina macOS DMG background.");
