// Moving least squares deformation, rigid variant: Schaefer, McPhail and Warren, "Image Deformation
// Using Moving Least Squares" (SIGGRAPH 2006), evaluated at mesh vertices. It is the cheap
// approximation shown while a pin is dragged; ARAP (arap.ts) gives the final shape.
//
// For a vertex v, control point i (at rest p_i, now q_i) has weight w_i = 1 / |p_i - v|^(2 alpha) with
// alpha = 1. p* and q* are the weighted centroids, p^_i = p_i - p*, q^_i = q_i - q*. The rigid
// transform minimising sum w_i |R p^_i - q^_i|^2 turns by (a, b) / |(a, b)| with
// a = sum w_i p^_i . q^_i and b = sum w_i p^_i x q^_i. The paper's closed form
// |v - p*| f_r(v) / |f_r(v)| + q* is that rotation applied to v - p*, plus q*, which is what is
// computed: f(v) = R (v - p*) + q*, R = [[c, -s], [s, c]].
//
// A vertex at a control point (squared distance at most 1e-200, which includes exactly there, and
// keeps every weight finite) maps to that control's target exactly; with several there, the first.
// No controls: a copy of the input. One control: p^ = q^ = 0, so R is the identity and the result a
// translation (computed as such, since rounding in w p / w would leave a meaningless (a, b)). Several
// controls all at one rest position give (a, b) from rounding noise likewise; pins never do that, as
// they sit on distinct vertices of a valid mesh. Control arrays of different lengths, odd lengths or non-finite control
// coordinates throw an Error with code 'bad_pose'; odd or non-finite vertices throw RangeError.
//
// Only + - * /, Math.sqrt, abs and max are used, in a fixed order, so the output is the same bits on
// every machine.

type BadPose = Error & { code: 'bad_pose' };

function badPose(message: string): BadPose {
  const error = new Error(`bad pose: ${message}`) as BadPose;
  error.code = 'bad_pose';
  return error;
}

const AT_CONTROL = 1e-200; // squared distance at or below which a vertex is at a control point

export function mlsRigid(vertices: Float64Array, from: Float64Array, to: Float64Array): Float64Array {
  if (vertices.length % 2 !== 0) throw new RangeError('vertices must be x, y pairs');
  for (let i = 0; i < vertices.length; i++) {
    if (!Number.isFinite(vertices[i])) throw new RangeError(`vertex ${i >> 1} has a coordinate that is not finite`);
  }
  if (from.length !== to.length) throw badPose(`${from.length / 2} control points at rest but ${to.length / 2} moved`);
  if (from.length % 2 !== 0) throw badPose('control points must be x, y pairs');
  for (let i = 0; i < from.length; i++) {
    if (!Number.isFinite(from[i]) || !Number.isFinite(to[i])) throw badPose(`control point ${i >> 1} is not finite`);
  }
  const out = Float64Array.from(vertices);
  const controls = from.length / 2;
  if (controls === 0) return out;
  const weight = new Float64Array(controls);
  for (let v = 0; v < vertices.length; v += 2) {
    const vx = vertices[v];
    const vy = vertices[v + 1];
    let at = -1;
    let total = 0;
    let pxSum = 0;
    let pySum = 0;
    let qxSum = 0;
    let qySum = 0;
    for (let i = 0; i < controls; i++) {
      const dx = from[2 * i] - vx;
      const dy = from[2 * i + 1] - vy;
      const distance2 = dx * dx + dy * dy;
      if (distance2 <= AT_CONTROL) {
        at = i;
        break;
      }
      const w = 1 / distance2;
      weight[i] = w;
      total += w;
      pxSum += w * from[2 * i];
      pySum += w * from[2 * i + 1];
      qxSum += w * to[2 * i];
      qySum += w * to[2 * i + 1];
    }
    if (at >= 0) {
      out[v] = to[2 * at];
      out[v + 1] = to[2 * at + 1];
      continue;
    }
    if (controls === 1) {
      // p^ and q^ are zero (up to the rounding of w p / w, which must not pick a rotation).
      out[v] = vx + (to[0] - from[0]);
      out[v + 1] = vy + (to[1] - from[1]);
      continue;
    }
    const px = pxSum / total;
    const py = pySum / total;
    const qx = qxSum / total;
    const qy = qySum / total;
    let a = 0;
    let b = 0;
    for (let i = 0; i < controls; i++) {
      const phx = from[2 * i] - px;
      const phy = from[2 * i + 1] - py;
      const qhx = to[2 * i] - qx;
      const qhy = to[2 * i + 1] - qy;
      a += weight[i] * (phx * qhx + phy * qhy);
      b += weight[i] * (phx * qhy - phy * qhx);
    }
    // (a, b) normalised; divided by its larger component first so the squares cannot overflow.
    let c = 1;
    let s = 0;
    const largest = Math.max(Math.abs(a), Math.abs(b));
    if (largest > 0) {
      const sa = a / largest;
      const sb = b / largest;
      const norm = Math.sqrt(sa * sa + sb * sb);
      c = sa / norm;
      s = sb / norm;
    }
    const rx = vx - px;
    const ry = vy - py;
    out[v] = c * rx - s * ry + qx;
    out[v + 1] = s * rx + c * ry + qy;
  }
  return out;
}
