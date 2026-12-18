// Reference rasteriser: textured triangle meshes drawn on the CPU, so preview and export get the same
// bytes on every machine. The result depends only on the arguments.
//
// Surface: premultiplied RGBA floats in 0..1, row-major, top row first.
// Texture: straight-alpha RGBA bytes, as decodePng gives them.
// Positions are output pixel coordinates and uvs texture pixel coordinates; in both, pixel (i, j)
// has its centre at (i + 0.5, j + 0.5).
//
// Coverage is decided in fixed point, not floating point. Every x and y is clamped to +-131072 px
// and snapped to 1/256 px (Math.round(v * 256), ties towards +infinity), so a coordinate is an
// integer below 2^25 in magnitude, and with surfaces at most 32768 px a side every edge-function
// value is an integer below 2^53, which a double holds exactly. Exact edge functions make the
// top-left rule exact: an edge shared by two triangles evaluates to exactly opposite values from
// its two sides, so a pixel centre on it belongs to exactly one triangle and two triangles sharing
// an edge cover every pixel once, for any vertex positions within the range. Floating-point edge
// functions round differently from the two sides and can drop or double pixels along the edge.
// Vertices beyond +-131072 px are clamped per coordinate, which changes the triangle's shape (shared
// vertices clamp alike, so tiling still holds).
//
// A pixel belongs to a triangle when its centre is strictly inside, or exactly on a top edge
// (horizontal, interior below) or a left edge. Edges are not anti-aliased; the texture's own alpha
// gives the soft silhouette. Each triangle is first put in a canonical vertex order (positive
// orientation, starting at the vertex with the smallest y, then x), so its pixels do not depend on
// its winding or on which index comes first. Triangles are drawn in array order; a triangle of zero
// area after snapping, with a non-finite position or uv, or whose uv set-up is not finite (uvs so
// far apart that interpolating them overflows), draws nothing.
//
// u, v are affine across a triangle: barycentric weights from the same exact edge values, computed
// for each pixel from those values (never accumulated), so clipping does not change a pixel.
// Sampling is bilinear on premultiplied texels, clamped at the texture border. The blend is
// premultiplied source-over scaled by opacity (clamped to 1; 0, negative or NaN draws nothing),
// computed in doubles and stored as float32 (IEEE round to nearest even).
//
// drawMesh answers the box of pixels it may have written, so a caller that keeps a surface between
// frames clears only that box (clearBox) and converts only the box the frame drew (toBgra8 with a
// box): the rest of the surface is transparent, and so are its bytes.

export type Surface = { width: number; height: number; data: Float32Array };
export type Texture = { width: number; height: number; rgba: Uint8Array };
// Pixels x0..x1, y0..y1 of a surface, both ends included.
export type Box = { x0: number; y0: number; x1: number; y1: number };

const SUBPIXEL = 256; // positions are snapped to 1/256 px
const CENTRE = 128; // a pixel centre, in 1/256 px
const MAX_SIDE = 32768; // largest surface side; keeps every edge-function value below 2^53
const LIMIT = 131072; // px: positions are clamped to +-LIMIT before snapping

function isSide(n: number): boolean {
  return Number.isInteger(n) && n >= 1 && n <= MAX_SIDE;
}

function checkSurface(surface: Surface): void {
  if (!isSide(surface.width) || !isSide(surface.height) || surface.data.length !== surface.width * surface.height * 4) {
    throw new RangeError(`surface must be 1..${MAX_SIDE} px a side with width * height * 4 floats`);
  }
}

export function createSurface(width: number, height: number): Surface {
  if (!isSide(width) || !isSide(height)) throw new RangeError(`surface size ${width}x${height} is not 1..${MAX_SIDE} px a side`);
  return { width, height, data: new Float32Array(width * height * 4) };
}

function checkBox(surface: Surface, box: Box): void {
  const { x0, y0, x1, y1 } = box;
  if (!(Number.isInteger(x0) && Number.isInteger(y0) && Number.isInteger(x1) && Number.isInteger(y1)
        && x0 >= 0 && y0 >= 0 && x0 <= x1 && y0 <= y1 && x1 < surface.width && y1 < surface.height)) {
    throw new RangeError(`box ${x0},${y0}..${x1},${y1} is not whole pixels on a ${surface.width}x${surface.height} surface`);
  }
}

// The box of `a` and `b` together; null for neither.
export function unionBox(a: Box | null, b: Box | null): Box | null {
  if (a === null) return b;
  if (b === null) return a;
  return { x0: a.x0 < b.x0 ? a.x0 : b.x0, y0: a.y0 < b.y0 ? a.y0 : b.y0, x1: a.x1 > b.x1 ? a.x1 : b.x1, y1: a.y1 > b.y1 ? a.y1 : b.y1 };
}

// Makes the pixels in `box` transparent again (null: none).
export function clearBox(surface: Surface, box: Box | null): void {
  checkSurface(surface);
  if (box === null) return;
  checkBox(surface, box);
  const { width, data } = surface;
  if (box.x0 === 0 && box.x1 === width - 1) {
    data.fill(0, box.y0 * width * 4, (box.y1 + 1) * width * 4);
    return;
  }
  for (let y = box.y0; y <= box.y1; y++) data.fill(0, (y * width + box.x0) * 4, (y * width + box.x1 + 1) * 4);
}

// Draws the mesh and answers the box of pixels it may have written (every pixel it did write is in it;
// null when it wrote none).
export function drawMesh(surface: Surface, texture: Texture, positions: Float64Array, uvs: Float64Array,
                         triangles: Uint32Array, opacity: number, uv?: Uint8Array): Box | null {
  checkSurface(surface);
  const tw = texture.width;
  const th = texture.height;
  const tex = texture.rgba;
  if (!Number.isInteger(tw) || !Number.isInteger(th) || tw < 1 || th < 1 || tex.length !== tw * th * 4) {
    throw new RangeError('texture must be at least 1x1 with width * height * 4 bytes');
  }
  if (positions.length % 2 !== 0) throw new RangeError('positions must be x, y pairs');
  if (uvs.length !== positions.length) throw new RangeError('uvs must have one u, v pair per position');
  if (triangles.length % 3 !== 0) throw new RangeError('triangles must be index triples');
  const vertexCount = positions.length / 2;
  for (let i = 0; i < triangles.length; i++) {
    const index = triangles[i];
    if (!(Number.isInteger(index) && index >= 0 && index < vertexCount)) {
      throw new RangeError(`triangle index ${index} is outside ${vertexCount} vertices`);
    }
  }
  if (!(opacity > 0)) return null;
  const alphaScale = (opacity > 1 ? 1 : opacity) / 255; // texel alpha 0..255 -> 0..1, times opacity
  const colourScale = alphaScale / 255; // texel colour * alpha 0..65025 -> 0..1, times opacity

  // Snapped positions in 1/256 px; NaN marks a vertex whose position or uv is not finite.
  const fixed = new Float64Array(positions.length);
  for (let i = 0; i < positions.length; i += 2) {
    const x = positions[i];
    const y = positions[i + 1];
    if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(uvs[i]) && Number.isFinite(uvs[i + 1])) {
      fixed[i] = Math.round((x < -LIMIT ? -LIMIT : x > LIMIT ? LIMIT : x) * SUBPIXEL);
      fixed[i + 1] = Math.round((y < -LIMIT ? -LIMIT : y > LIMIT ? LIMIT : y) * SUBPIXEL);
    } else {
      fixed[i] = NaN;
      fixed[i + 1] = NaN;
    }
  }

  const width = surface.width;
  const height = surface.height;
  const data = surface.data;
  const lastTx = tw - 1;
  const lastTy = th - 1;
  let boxX0 = width;
  let boxY0 = height;
  let boxX1 = -1;
  let boxY1 = -1;

  for (let t = 0; t < triangles.length; t += 3) {
    let p = triangles[t] * 2;
    let q = triangles[t + 1] * 2;
    let r = triangles[t + 2] * 2;
    if (Number.isNaN(fixed[p]) || Number.isNaN(fixed[q]) || Number.isNaN(fixed[r])) continue;
    let area = (fixed[q] - fixed[p]) * (fixed[r + 1] - fixed[p + 1]) - (fixed[q + 1] - fixed[p + 1]) * (fixed[r] - fixed[p]);
    if (area === 0) continue;
    if (area < 0) {
      const swap = q;
      q = r;
      r = swap;
      area = -area;
    }
    // Start at the vertex with the smallest (y, x); rotating keeps the orientation.
    const qFirst = fixed[q + 1] < fixed[p + 1] || (fixed[q + 1] === fixed[p + 1] && fixed[q] < fixed[p]);
    const rFirst = fixed[r + 1] < fixed[p + 1] || (fixed[r + 1] === fixed[p + 1] && fixed[r] < fixed[p]);
    const rBeforeQ = fixed[r + 1] < fixed[q + 1] || (fixed[r + 1] === fixed[q + 1] && fixed[r] < fixed[q]);
    if (qFirst && !rBeforeQ) {
      const first = q;
      q = r;
      r = p;
      p = first;
    } else if (rFirst && rBeforeQ) {
      const first = r;
      r = q;
      q = p;
      p = first;
    }
    const ax = fixed[p];
    const ay = fixed[p + 1];
    const bx = fixed[q];
    const by = fixed[q + 1];
    const cx = fixed[r];
    const cy = fixed[r + 1];

    // Pixels whose centres can be inside, clipped to the surface.
    let x0 = Math.ceil((Math.min(ax, bx, cx) - CENTRE) / SUBPIXEL);
    let x1 = Math.floor((Math.max(ax, bx, cx) - CENTRE) / SUBPIXEL);
    let y0 = Math.ceil((Math.min(ay, by, cy) - CENTRE) / SUBPIXEL);
    let y1 = Math.floor((Math.max(ay, by, cy) - CENTRE) / SUBPIXEL);
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > width - 1) x1 = width - 1;
    if (y1 > height - 1) y1 = height - 1;
    if (x0 > x1 || y0 > y1) continue;

    // Edge AB at P: (bx - ax)(Py - ay) - (by - ay)(Px - ax), positive inside; likewise BC and CA.
    // A pixel on an edge counts only for a top-left edge: bias 0 there, -1 elsewhere.
    const abx = bx - ax;
    const aby = by - ay;
    const bcx = cx - bx;
    const bcy = cy - by;
    const cax = ax - cx;
    const cay = ay - cy;
    const biasAB = aby < 0 || (aby === 0 && abx > 0) ? 0 : -1;
    const biasBC = bcy < 0 || (bcy === 0 && bcx > 0) ? 0 : -1;
    const biasCA = cay < 0 || (cay === 0 && cax > 0) ? 0 : -1;
    const stepAB = -aby * SUBPIXEL;
    const stepBC = -bcy * SUBPIXEL;
    const stepCA = -cay * SUBPIXEL;
    // The weight of B is E_CA / area and of C is E_AB / area: u = uA + E_CA (uB - uA)/area + E_AB (uC - uA)/area.
    const ua = uvs[p];
    const va = uvs[p + 1];
    const kub = (uvs[q] - ua) / area;
    const kvb = (uvs[q + 1] - va) / area;
    const kuc = (uvs[r] - ua) / area;
    const kvc = (uvs[r + 1] - va) / area;
    // At a covered pixel 0 <= E_CA, E_AB <= area, so |u| <= |uA| + area (|kub| + |kuc|), likewise v;
    // twice that still finite keeps every interpolated u, v finite, so no pixel can become NaN.
    const uBound = Math.abs(ua) + (Math.abs(kub) + Math.abs(kuc)) * area;
    const vBound = Math.abs(va) + (Math.abs(kvb) + Math.abs(kvc)) * area;
    if (!(uBound * 2 < Infinity && vBound * 2 < Infinity)) continue;
    if (x0 < boxX0) boxX0 = x0;
    if (y0 < boxY0) boxY0 = y0;
    if (x1 > boxX1) boxX1 = x1;
    if (y1 > boxY1) boxY1 = y1;

    const left = x0 * SUBPIXEL + CENTRE;
    for (let y = y0; y <= y1; y++) {
      const py = y * SUBPIXEL + CENTRE;
      // A row starts at the first pixel no edge that grows to the right rules out: for such an edge
      // with value f < 0 at `left`, no pixel before left + floor(-f / step) can be inside. The quotient
      // of two exact integers is correctly rounded, so its floor is never past the first pixel that
      // passes the exact test (and a start past x1 only skips a row with nothing inside); the pixels
      // from the start on are tested exactly as before, with the same edge values.
      let start = x0;
      const fAB = abx * (py - ay) - aby * (left - ax) + biasAB;
      const fBC = bcx * (py - by) - bcy * (left - bx) + biasBC;
      const fCA = cax * (py - cy) - cay * (left - cx) + biasCA;
      if (fAB < 0 && stepAB > 0) start = Math.max(start, x0 + Math.floor(-fAB / stepAB));
      if (fBC < 0 && stepBC > 0) start = Math.max(start, x0 + Math.floor(-fBC / stepBC));
      if (fCA < 0 && stepCA > 0) start = Math.max(start, x0 + Math.floor(-fCA / stepCA));
      if (start > x1) continue;
      const px = start * SUBPIXEL + CENTRE;
      let eAB = abx * (py - ay) - aby * (px - ax);
      let eBC = bcx * (py - by) - bcy * (px - bx);
      let eCA = cax * (py - cy) - cay * (px - cx);
      let entered = false;
      let o = (y * width + start) * 4;
      for (let x = start; x <= x1; x++, o += 4, eAB += stepAB, eBC += stepBC, eCA += stepCA) {
        if (eAB + biasAB < 0 || eBC + biasBC < 0 || eCA + biasCA < 0) {
          if (entered) break; // a row meets a triangle in one run of pixels
          continue;
        }
        entered = true;

        const tx = ua + eCA * kub + eAB * kuc - 0.5;
        const ty = va + eCA * kvb + eAB * kvc - 0.5;
        if (uv) {
          // 1..65535 covers the whole texture edge to edge. (0,0) means outside the mesh.
          const u = 1 + Math.round(Math.min(1, Math.max(0, (tx + 0.5) / tw)) * 65534);
          const v = 1 + Math.round(Math.min(1, Math.max(0, (ty + 0.5) / th)) * 65534);
          uv[o] = u; uv[o + 1] = u >>> 8;
          uv[o + 2] = v; uv[o + 3] = v >>> 8;
          continue;
        }
        let ix = Math.floor(tx);
        let iy = Math.floor(ty);
        const fx = tx - ix;
        const fy = ty - iy;
        let ix1 = ix + 1;
        let iy1 = iy + 1;
        if (ix < 0) {
          ix = 0;
          if (ix1 < 0) ix1 = 0;
        } else if (ix1 > lastTx) {
          ix1 = lastTx;
          if (ix > lastTx) ix = lastTx;
        }
        if (iy < 0) {
          iy = 0;
          if (iy1 < 0) iy1 = 0;
        } else if (iy1 > lastTy) {
          iy1 = lastTy;
          if (iy > lastTy) iy = lastTy;
        }
        const k00 = (iy * tw + ix) * 4;
        const k10 = (iy * tw + ix1) * 4;
        const k01 = (iy1 * tw + ix) * 4;
        const k11 = (iy1 * tw + ix1) * 4;
        const a00 = tex[k00 + 3];
        const a10 = tex[k10 + 3];
        const a01 = tex[k01 + 3];
        const a11 = tex[k11 + 3];
        const aTop = a00 + (a10 - a00) * fx;
        const aBottom = a01 + (a11 - a01) * fx;
        const alpha = aTop + (aBottom - aTop) * fy;
        if (alpha === 0) continue; // nothing to add; dst * 1 is dst

        // Premultiplied texels in 0..65025 (colour byte * alpha byte), then the same two lerps.
        const r00 = tex[k00] * a00;
        const r10 = tex[k10] * a10;
        const r01 = tex[k01] * a01;
        const r11 = tex[k11] * a11;
        const g00 = tex[k00 + 1] * a00;
        const g10 = tex[k10 + 1] * a10;
        const g01 = tex[k01 + 1] * a01;
        const g11 = tex[k11 + 1] * a11;
        const b00 = tex[k00 + 2] * a00;
        const b10 = tex[k10 + 2] * a10;
        const b01 = tex[k01 + 2] * a01;
        const b11 = tex[k11 + 2] * a11;
        const rTop = r00 + (r10 - r00) * fx;
        const gTop = g00 + (g10 - g00) * fx;
        const bTop = b00 + (b10 - b00) * fx;
        const red = rTop + (r01 + (r11 - r01) * fx - rTop) * fy;
        const green = gTop + (g01 + (g11 - g01) * fx - gTop) * fy;
        const blue = bTop + (b01 + (b11 - b01) * fx - bTop) * fy;

        const sa = alpha * alphaScale;
        const keep = 1 - sa;
        data[o] = red * colourScale + data[o] * keep;
        data[o + 1] = green * colourScale + data[o + 1] * keep;
        data[o + 2] = blue * colourScale + data[o + 2] * keep;
        data[o + 3] = sa + data[o + 3] * keep;
      }
    }
  }
  return boxX1 < 0 ? null : { x0: boxX0, y0: boxY0, x1: boxX1, y1: boxY1 };
}

// Straight-alpha BGRA bytes: alpha rounds half up; colours are un-premultiplied, rounded half up and
// clamped to 255. A pixel whose alpha byte is 0 is all four bytes 0. With a box only the pixels in it
// are converted and every other pixel is 0: the caller vouches that the surface is transparent outside
// it (null: everywhere), as it is outside the boxes drawMesh answered on a clear surface.
export function toBgra8(surface: Surface, box?: Box | null): Uint8Array {
  checkSurface(surface);
  const data = surface.data;
  const out = new Uint8Array(data.length);
  if (box === null) return out;
  const { width, height } = surface;
  const { x0, y0, x1, y1 } = box === undefined ? { x0: 0, y0: 0, x1: width - 1, y1: height - 1 } : box;
  if (box !== undefined) checkBox(surface, box);
  for (let y = y0; y <= y1; y++) {
    const end = (y * width + x1 + 1) * 4;
    for (let i = (y * width + x0) * 4; i < end; i += 4) {
      const a = data[i + 3];
      const alpha = Math.round(a * 255);
      if (!(alpha > 0)) continue;
      const scale = 255 / a;
      const r = Math.round(data[i] * scale);
      const g = Math.round(data[i + 1] * scale);
      const b = Math.round(data[i + 2] * scale);
      out[i] = b > 255 ? 255 : b;
      out[i + 1] = g > 255 ? 255 : g;
      out[i + 2] = r > 255 ? 255 : r;
      out[i + 3] = alpha > 255 ? 255 : alpha;
    }
  }
  return out;
}
