//! 几何内核：SDF 实体树。
//!
//! 设计约束（见 SPEC §0.2）：
//! - 不暴露拓扑选择（face/edge），因此不存在"拓扑命名"问题；
//! - 圆角是**基元参数**，不是后置操作；
//! - 所有节点不可变、无副作用，可安全地按结构签名哈希。

use std::fmt::Write;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct V3 {
    pub x: f64,
    pub y: f64,
    pub z: f64,
}

impl V3 {
    pub const fn new(x: f64, y: f64, z: f64) -> Self {
        V3 { x, y, z }
    }
    pub fn zero() -> Self {
        V3::new(0.0, 0.0, 0.0)
    }
    pub fn splat(v: f64) -> Self {
        V3::new(v, v, v)
    }
    pub fn add(self, o: V3) -> V3 {
        V3::new(self.x + o.x, self.y + o.y, self.z + o.z)
    }
    pub fn sub(self, o: V3) -> V3 {
        V3::new(self.x - o.x, self.y - o.y, self.z - o.z)
    }
    pub fn scale(self, s: f64) -> V3 {
        V3::new(self.x * s, self.y * s, self.z * s)
    }
    pub fn mul(self, o: V3) -> V3 {
        V3::new(self.x * o.x, self.y * o.y, self.z * o.z)
    }
    pub fn dot(self, o: V3) -> f64 {
        self.x * o.x + self.y * o.y + self.z * o.z
    }
    pub fn cross(self, o: V3) -> V3 {
        V3::new(
            self.y * o.z - self.z * o.y,
            self.z * o.x - self.x * o.z,
            self.x * o.y - self.y * o.x,
        )
    }
    pub fn len(self) -> f64 {
        self.dot(self).sqrt()
    }
    pub fn norm(self) -> V3 {
        let l = self.len();
        if l < 1e-15 {
            V3::zero()
        } else {
            self.scale(1.0 / l)
        }
    }
    pub fn abs(self) -> V3 {
        V3::new(self.x.abs(), self.y.abs(), self.z.abs())
    }
    pub fn vmin(self, o: V3) -> V3 {
        V3::new(self.x.min(o.x), self.y.min(o.y), self.z.min(o.z))
    }
    pub fn vmax(self, o: V3) -> V3 {
        V3::new(self.x.max(o.x), self.y.max(o.y), self.z.max(o.z))
    }
    pub fn maxc(self) -> f64 {
        self.x.max(self.y).max(self.z)
    }
    pub fn minc(self) -> f64 {
        self.x.min(self.y).min(self.z)
    }
}

/// 行主序 3x3 矩阵，约定 `local = p * m`（p 为行向量）。
pub type M3 = [f64; 9];

pub fn m3_identity() -> M3 {
    [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
}

pub fn m3_apply_row(v: V3, m: &M3) -> V3 {
    V3::new(
        v.x * m[0] + v.y * m[3] + v.z * m[6],
        v.x * m[1] + v.y * m[4] + v.z * m[7],
        v.x * m[2] + v.y * m[5] + v.z * m[8],
    )
}

pub fn m3_transpose(m: &M3) -> M3 {
    [
        m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8],
    ]
}

/// 右手定则旋转。约定 `local = (p - t) * m`（行向量），
/// 因此 m 就是标准 Rodrigues 矩阵 R（因为 (R^T p)^T = p R）。
pub fn rot_matrix(axis: V3, deg: f64) -> M3 {
    let a = axis.norm();
    let th = deg.to_radians();
    let (s, c) = (th.sin(), th.cos());
    let t = 1.0 - c;
    // 标准列向量矩阵 R
    let r = [
        t * a.x * a.x + c,
        t * a.x * a.y - s * a.z,
        t * a.x * a.z + s * a.y,
        t * a.x * a.y + s * a.z,
        t * a.y * a.y + c,
        t * a.y * a.z - s * a.x,
        t * a.x * a.z - s * a.y,
        t * a.y * a.z + s * a.x,
        t * a.z * a.z + c,
    ];
    r
}

pub fn mirror_matrix(axis: char) -> M3 {
    match axis {
        'x' => [-1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
        'y' => [1.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 1.0],
        _ => [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, -1.0],
    }
}

/// 结构签名用的浮点格式化：最短可往返表示，保证跨运行稳定。
pub fn fnum(x: f64) -> String {
    if x == 0.0 {
        return "0".to_string();
    }
    format!("{:?}", x)
}

// ---------------------------------------------------------------- 2D 工具
pub fn poly_sdf(px: f64, py: f64, pts: &[(f64, f64)]) -> f64 {
    let n = pts.len();
    let mut d2 = f64::INFINITY;
    let mut inside = false;
    for i in 0..n {
        let (ax, ay) = pts[i];
        let (bx, by) = pts[(i + 1) % n];
        let ex = bx - ax;
        let ey = by - ay;
        let wx = px - ax;
        let wy = py - ay;
        let ee = ex * ex + ey * ey;
        let t = if ee > 0.0 {
            ((wx * ex + wy * ey) / ee).clamp(0.0, 1.0)
        } else {
            0.0
        };
        let qx = wx - ex * t;
        let qy = wy - ey * t;
        // 落在回转轴（rho=0）上的边不是真实表面，不参与距离
        if !(ax == 0.0 && bx == 0.0) {
            d2 = d2.min(qx * qx + qy * qy);
        }
        let c1 = py >= ay;
        let c2 = py < by;
        let c3 = ex * wy > ey * wx;
        if (c1 && c2 && c3) || (!c1 && !c2 && !c3) {
            inside = !inside;
        }
    }
    let d = d2.sqrt();
    if inside {
        -d
    } else {
        d
    }
}

pub fn polygon_area(pts: &[(f64, f64)]) -> f64 {
    let n = pts.len();
    let mut a = 0.0;
    for i in 0..n {
        let (x0, y0) = pts[i];
        let (x1, y1) = pts[(i + 1) % n];
        a += x0 * y1 - x1 * y0;
    }
    a * 0.5
}

pub fn ensure_ccw(pts: &mut Vec<(f64, f64)>) {
    if polygon_area(pts) < 0.0 {
        pts.reverse();
    }
}

pub fn is_convex(pts: &[(f64, f64)]) -> bool {
    let n = pts.len();
    let mut sign = 0.0;
    for i in 0..n {
        let (ax, ay) = pts[i];
        let (bx, by) = pts[(i + 1) % n];
        let (cx, cy) = pts[(i + 2) % n];
        let cr = (bx - ax) * (cy - by) - (by - ay) * (cx - bx);
        if cr.abs() < 1e-12 {
            continue;
        }
        if sign == 0.0 {
            sign = cr;
        } else if cr * sign < 0.0 {
            return false;
        }
    }
    true
}

/// 凸多边形向内偏移 r；圆角 = 内偏多边形 ⊕ 圆盘，因此用 `sdPoly - r` 表达。
pub fn inset_convex(pts: &[(f64, f64)], r: f64) -> Option<Vec<(f64, f64)>> {
    if !is_convex(pts) {
        return None;
    }
    let n = pts.len();
    let mut lines: Vec<((f64, f64), (f64, f64))> = Vec::new();
    for i in 0..n {
        let (ax, ay) = pts[i];
        let (bx, by) = pts[(i + 1) % n];
        let ex = bx - ax;
        let ey = by - ay;
        let l = (ex * ex + ey * ey).sqrt();
        if l < 1e-12 {
            return None;
        }
        // CCW 多边形外法线
        let nx = ey / l;
        let ny = -ex / l;
        lines.push(((ax - nx * r, ay - ny * r), (ex / l, ey / l)));
    }
    let mut out = Vec::with_capacity(n);
    for i in 0..n {
        let (p1, d1) = lines[(i + n - 1) % n];
        let (p2, d2) = lines[i];
        let den = d1.0 * d2.1 - d1.1 * d2.0;
        if den.abs() < 1e-12 {
            out.push(p2);
            continue;
        }
        let t = ((p2.0 - p1.0) * d2.1 - (p2.1 - p1.1) * d2.0) / den;
        out.push((p1.0 + d1.0 * t, p1.1 + d1.1 * t));
    }
    Some(out)
}

// ---------------------------------------------------------------- 节点
#[derive(Clone, Debug)]
pub enum Node {
    Box { w: f64, d: f64, h: f64, r: f64 },
    Prism { pts: Vec<(f64, f64)>, h: f64, r: f64, inner: Option<Vec<(f64, f64)>> },
    Revolve { prof: Vec<(f64, f64)>, r: f64, inner: Option<Vec<(f64, f64)>>, kind: &'static str },
    Union(Vec<Node>),
    Diff(Box<Node>, Box<Node>),
    Inter(Box<Node>, Box<Node>),
    Offset { a: Box<Node>, d: f64 },
    Shell { a: Box<Node>, t: f64 },
    Xform { a: Box<Node>, m: M3, mi: M3, t: V3, s: f64 },
}

impl Node {
    pub fn eval(&self, p: V3) -> f64 {
        match self {
            Node::Box { w, d, h, r } => {
                let half = V3::new(w / 2.0 - r, d / 2.0 - r, h / 2.0 - r);
                let q = p.abs().sub(half);
                let outside = V3::new(q.x.max(0.0), q.y.max(0.0), q.z.max(0.0)).len();
                outside + q.maxc().min(0.0) - r
            }
            Node::Prism { pts, h, r, inner } => {
                let d2 = match inner {
                    Some(ins) => poly_sdf(p.x, p.y, ins) - r,
                    None => poly_sdf(p.x, p.y, pts),
                };
                let dz = p.z.abs() - h / 2.0;
                d2.max(dz)
            }
            Node::Revolve { prof, r, inner, .. } => {
                // 轴线上的点对 2D 绕数判定是退化的，给一个极小偏移消除歧义
                let rho = (p.x * p.x + p.y * p.y).sqrt().max(1e-9);
                match inner {
                    Some(ins) => poly_sdf(rho, p.z, ins) - r,
                    None => poly_sdf(rho, p.z, prof),
                }
            }
            Node::Union(items) => {
                let mut d = f64::INFINITY;
                for it in items {
                    d = d.min(it.eval(p));
                }
                d
            }
            Node::Diff(a, b) => a.eval(p).max(-b.eval(p)),
            Node::Inter(a, b) => a.eval(p).max(b.eval(p)),
            Node::Offset { a, d } => a.eval(p) - d,
            Node::Shell { a, t } => {
                let d = a.eval(p);
                d.max(-d - t)
            }
            Node::Xform { a, m, t, s, .. } => {
                let mut q = m3_apply_row(p.sub(*t), m);
                if *s != 1.0 {
                    q = q.scale(1.0 / s);
                }
                let d = a.eval(q);
                if *s != 1.0 {
                    d * s
                } else {
                    d
                }
            }
        }
    }

    pub fn bounds(&self) -> (V3, V3) {
        match self {
            Node::Box { w, d, h, .. } => (
                V3::new(-w / 2.0, -d / 2.0, -h / 2.0),
                V3::new(w / 2.0, d / 2.0, h / 2.0),
            ),
            Node::Prism { pts, h, .. } => {
                let mut lo = V3::new(f64::INFINITY, f64::INFINITY, -h / 2.0);
                let mut hi = V3::new(f64::NEG_INFINITY, f64::NEG_INFINITY, h / 2.0);
                for (x, y) in pts {
                    lo.x = lo.x.min(*x);
                    lo.y = lo.y.min(*y);
                    hi.x = hi.x.max(*x);
                    hi.y = hi.y.max(*y);
                }
                (lo, hi)
            }
            Node::Revolve { prof, .. } => {
                let mut rmax = 0.0f64;
                let mut zlo = f64::INFINITY;
                let mut zhi = f64::NEG_INFINITY;
                for (rho, z) in prof {
                    rmax = rmax.max(*rho);
                    zlo = zlo.min(*z);
                    zhi = zhi.max(*z);
                }
                (V3::new(-rmax, -rmax, zlo), V3::new(rmax, rmax, zhi))
            }
            Node::Union(items) => {
                let mut lo = V3::splat(f64::INFINITY);
                let mut hi = V3::splat(f64::NEG_INFINITY);
                for it in items {
                    let (a, b) = it.bounds();
                    lo = lo.vmin(a);
                    hi = hi.vmax(b);
                }
                (lo, hi)
            }
            Node::Diff(a, _) => a.bounds(),
            Node::Inter(a, b) => {
                let (al, ah) = a.bounds();
                let (bl, bh) = b.bounds();
                (al.vmax(bl), ah.vmin(bh))
            }
            Node::Offset { a, d } => {
                let (lo, hi) = a.bounds();
                (lo.sub(V3::splat(*d)), hi.add(V3::splat(*d)))
            }
            Node::Shell { a, .. } => a.bounds(),
            Node::Xform { a, mi, t, s, .. } => {
                let (lo, hi) = a.bounds();
                let mut wlo = V3::splat(f64::INFINITY);
                let mut whi = V3::splat(f64::NEG_INFINITY);
                for i in 0..8 {
                    let c = V3::new(
                        if i & 1 == 0 { lo.x } else { hi.x },
                        if i & 2 == 0 { lo.y } else { hi.y },
                        if i & 4 == 0 { lo.z } else { hi.z },
                    )
                    .scale(*s);
                    let w = m3_apply_row(c, mi).add(*t);
                    wlo = wlo.vmin(w);
                    whi = whi.vmax(w);
                }
                (wlo, whi)
            }
        }
    }

    /// 结构签名：同签名 ⇒ 同几何（用于缓存、diff 与去重）。
    pub fn sig(&self) -> String {
        let mut s = String::new();
        self.write_sig(&mut s);
        s
    }

    fn write_sig(&self, out: &mut String) {
        match self {
            Node::Box { w, d, h, r } => {
                let _ = write!(out, "B({},{},{},{})", fnum(*w), fnum(*d), fnum(*h), fnum(*r));
            }
            Node::Prism { pts, h, r, .. } => {
                let _ = write!(out, "P{},{}[", fnum(*h), fnum(*r));
                for (x, y) in pts {
                    let _ = write!(out, "{}:{};", fnum(*x), fnum(*y));
                }
                out.push(']');
            }
            Node::Revolve { prof, r, .. } => {
                let _ = write!(out, "R{},{}[", fnum(*r), fnum(prof.len() as f64));
                for (x, y) in prof {
                    let _ = write!(out, "{}:{};", fnum(*x), fnum(*y));
                }
                out.push(']');
            }
            Node::Union(items) => {
                out.push_str("U(");
                for it in items {
                    it.write_sig(out);
                    out.push(',');
                }
                out.push(')');
            }
            Node::Diff(a, b) => {
                out.push_str("D(");
                a.write_sig(out);
                out.push(',');
                b.write_sig(out);
                out.push(')');
            }
            Node::Inter(a, b) => {
                out.push_str("I(");
                a.write_sig(out);
                out.push(',');
                b.write_sig(out);
                out.push(')');
            }
            Node::Offset { a, d } => {
                let _ = write!(out, "O{}(", fnum(*d));
                a.write_sig(out);
                out.push(')');
            }
            Node::Shell { a, t } => {
                let _ = write!(out, "S{}(", fnum(*t));
                a.write_sig(out);
                out.push(')');
            }
            Node::Xform { a, m, t, s, .. } => {
                out.push_str("X[");
                for v in m.iter() {
                    let _ = write!(out, "{},", fnum(*v));
                }
                let _ = write!(out, "]{}:{}(", fnum(*s), fnum(t.x));
                let _ = write!(out, "{}:{}:", fnum(t.y), fnum(t.z));
                a.write_sig(out);
                out.push(')');
            }
        }
    }

    /// 单行结构描述，供 outline 使用。
    pub fn summary(&self) -> String {
        let mut s = String::new();
        self.write_summary(&mut s, 0);
        s
    }

    fn write_summary(&self, out: &mut String, depth: usize) {
        match self {
            Node::Box { w, d, h, r } => {
                if *r > 0.0 {
                    let _ = write!(out, "box({}x{}x{},r={})", fnum(*w), fnum(*d), fnum(*h), fnum(*r));
                } else {
                    let _ = write!(out, "box({}x{}x{})", fnum(*w), fnum(*d), fnum(*h));
                }
            }
            Node::Prism { pts, h, r, .. } => {
                if *r > 0.0 {
                    let _ = write!(out, "prism({}pt,h={},r={})", pts.len(), fnum(*h), fnum(*r));
                } else {
                    let _ = write!(out, "prism({}pt,h={})", pts.len(), fnum(*h));
                }
            }
            Node::Revolve { prof, kind, .. } => {
                let _ = write!(out, "{}({}pt)", kind, prof.len());
            }
            Node::Union(items) => {
                out.push('(');
                for (i, it) in items.iter().enumerate() {
                    if i > 0 {
                        out.push_str(" + ");
                    }
                    if depth > 2 {
                        out.push('~');
                    } else {
                        it.write_summary(out, depth + 1);
                    }
                }
                out.push(')');
            }
            Node::Diff(a, b) => {
                out.push('(');
                if depth > 2 {
                    out.push('~');
                } else {
                    a.write_summary(out, depth + 1);
                }
                out.push_str(" - ");
                if depth > 2 {
                    out.push('~');
                } else {
                    b.write_summary(out, depth + 1);
                }
                out.push(')');
            }
            Node::Inter(a, b) => {
                out.push('(');
                a.write_summary(out, depth + 1);
                out.push_str(" & ");
                b.write_summary(out, depth + 1);
                out.push(')');
            }
            Node::Offset { a, d } => {
                let _ = write!(out, "(offset {} ", fnum(*d));
                a.write_summary(out, depth + 1);
                out.push(')');
            }
            Node::Shell { a, t } => {
                let _ = write!(out, "(shell {} ", fnum(*t));
                a.write_summary(out, depth + 1);
                out.push(')');
            }
            Node::Xform { a, .. } => a.write_summary(out, depth),
        }
    }
}
