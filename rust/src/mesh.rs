//! 采样 + surface nets：把 SDF 实体树变成水密三角网格，并给出度量。

use crate::err::{FErr, R};
use crate::geom::{Node, V3};

#[derive(Clone, Debug)]
pub struct MeshData {
    pub verts: Vec<[f64; 3]>,
    pub tris: Vec<[u32; 3]>,
    pub volume: f64,
    pub area: f64,
    pub centroid: [f64; 3],
    pub res: f64,
    /// 诊断用：三角形有符号体积的绝对值之和。与 volume 相差大 ⇒ 朝向不一致。
    pub vol_abs: f64,
}

const MAX_CORNERS: usize = 7_000_000;
const TARGET_DIV: f64 = 140.0;

pub fn auto_res(node: &Node) -> f64 {
    let (lo, hi) = node.bounds();
    let ext = (hi.x - lo.x).max(hi.y - lo.y).max(hi.z - lo.z);
    if ext <= 1e-9 {
        return 0.5;
    }
    (ext / TARGET_DIV).max(1e-3)
}

pub fn build(node: &Node, res: Option<f64>, tol: f64) -> R<MeshData> {
    let mut res = res.unwrap_or_else(|| auto_res(node));
    if res <= 0.0 {
        return Err(FErr::new("E_RES", "res 必须为正"));
    }
    // tol 是上限：实现只能更细，不能更粗
    if tol > 0.0 && res > tol * 20.0 {
        res = tol * 20.0;
    }

    let (lo0, hi0) = node.bounds();
    if !(lo0.x.is_finite() && hi0.x.is_finite()) {
        return Err(FErr::new("E_GEOM", "实体包围盒无效"));
    }
    let ext = (hi0.x - lo0.x).max(hi0.y - lo0.y).max(hi0.z - lo0.z);
    if ext <= 1e-9 {
        return Err(FErr::new("E_GEOM", "实体包围盒退化（尺寸为 0）"));
    }
    let pad = 3.0 * res;
    let lo = V3::new(lo0.x - pad, lo0.y - pad, lo0.z - pad);
    let hi = V3::new(hi0.x + pad, hi0.y + pad, hi0.z + pad);

    let mut n = [
        (((hi.x - lo.x) / res).ceil() as usize + 1).max(3),
        (((hi.y - lo.y) / res).ceil() as usize + 1).max(3),
        (((hi.z - lo.z) / res).ceil() as usize + 1).max(3),
    ];
    while n[0] * n[1] * n[2] > MAX_CORNERS {
        res *= 1.25;
        n = [
            (((hi.x - lo.x) / res).ceil() as usize + 1).max(3),
            (((hi.y - lo.y) / res).ceil() as usize + 1).max(3),
            (((hi.z - lo.z) / res).ceil() as usize + 1).max(3),
        ];
    }

    let (nx, ny, nz) = (n[0], n[1], n[2]);
    let mut f = vec![0f32; nx * ny * nz];
    for i in 0..nx {
        let x = lo.x + res * i as f64;
        for j in 0..ny {
            let y = lo.y + res * j as f64;
            let base = (i * ny + j) * nz;
            for k in 0..nz {
                let z = lo.z + res * k as f64;
                f[base + k] = node.eval(V3::new(x, y, z)) as f32;
            }
        }
    }

    let (verts, tris) = surface_nets(&f, nx, ny, nz, lo, res);
    if tris.is_empty() {
        return Err(FErr::new("E_EMPTY", "采样分辨率下没有捕捉到表面").hint("减小 res 或检查实体尺寸"));
    }

    let mut volume = 0.0;
    let mut vol_abs = 0.0;
    let mut area = 0.0;
    let mut cx = [0.0f64; 3];
    for t in &tris {
        let a = verts[t[0] as usize];
        let b = verts[t[1] as usize];
        let c = verts[t[2] as usize];
        let v0 = V3::new(a[0], a[1], a[2]);
        let v1 = V3::new(b[0], b[1], b[2]);
        let v2 = V3::new(c[0], c[1], c[2]);
        let cr = v1.sub(v0).cross(v2.sub(v0));
        area += 0.5 * cr.len();
        let tv = v0.dot(v1.cross(v2)) / 6.0;
        volume += tv;
        vol_abs += tv.abs();
        let tet_c = [
            (v0.x + v1.x + v2.x) / 4.0,
            (v0.y + v1.y + v2.y) / 4.0,
            (v0.z + v1.z + v2.z) / 4.0,
        ];
        for d in 0..3 {
            cx[d] += tet_c[d] * tv;
        }
    }
    if volume < 0.0 {
        volume = -volume;
        for d in 0..3 {
            cx[d] = -cx[d];
        }
    }
    let centroid = if volume.abs() > 1e-12 {
        [cx[0] / volume, cx[1] / volume, cx[2] / volume]
    } else {
        [0.0, 0.0, 0.0]
    };

    Ok(MeshData { verts, tris, volume, area, centroid, res, vol_abs })
}

fn surface_nets(
    f: &[f32],
    nx: usize,
    ny: usize,
    nz: usize,
    lo: V3,
    res: f64,
) -> (Vec<[f64; 3]>, Vec<[u32; 3]>) {
    let cnx = nx - 1;
    let cny = ny - 1;
    let cnz = nz - 1;
    let ncell = cnx * cny * cnz;
    let mut acc = vec![[0.0f64; 3]; ncell];
    let mut cnt = vec![0u32; ncell];
    // 每个跨越边记录 4 个相邻格 + 该边的基点（用于查 SDF 梯度定朝向）
    let mut quads: Vec<([usize; 4], [usize; 3])> = Vec::new();

    let at = |i: usize, j: usize, k: usize| (i * ny + j) * nz + k;
    let cid = |i: usize, j: usize, k: usize| (i * cny + j) * cnz + k;

    // ---- X 向边
    for i in 0..nx - 1 {
        for j in 0..ny {
            for k in 0..nz {
                let a = f[at(i, j, k)];
                let b = f[at(i + 1, j, k)];
                if (a < 0.0) == (b < 0.0) {
                    continue;
                }
                let t = (a as f64) / ((a - b) as f64);
                let p = [
                    lo.x + res * (i as f64 + t),
                    lo.y + res * j as f64,
                    lo.z + res * k as f64,
                ];
                if j == 0 || k == 0 || j > cny - 1 || k > cnz - 1 {
                    continue;
                }
                let cells = [cid(i, j - 1, k - 1), cid(i, j, k - 1), cid(i, j, k), cid(i, j - 1, k)];
                for c in cells.iter() {
                    acc[*c][0] += p[0];
                    acc[*c][1] += p[1];
                    acc[*c][2] += p[2];
                    cnt[*c] += 1;
                }
                quads.push((cells, [i, j, k]));
            }
        }
    }

    // ---- Y 向边
    for i in 0..nx {
        for j in 0..ny - 1 {
            for k in 0..nz {
                let a = f[at(i, j, k)];
                let b = f[at(i, j + 1, k)];
                if (a < 0.0) == (b < 0.0) {
                    continue;
                }
                let t = (a as f64) / ((a - b) as f64);
                let p = [
                    lo.x + res * i as f64,
                    lo.y + res * (j as f64 + t),
                    lo.z + res * k as f64,
                ];
                if i == 0 || k == 0 || i > cnx - 1 || k > cnz - 1 {
                    continue;
                }
                let cells = [cid(i - 1, j, k - 1), cid(i - 1, j, k), cid(i, j, k), cid(i, j, k - 1)];
                for c in cells.iter() {
                    acc[*c][0] += p[0];
                    acc[*c][1] += p[1];
                    acc[*c][2] += p[2];
                    cnt[*c] += 1;
                }
                quads.push((cells, [i, j, k]));
            }
        }
    }

    // ---- Z 向边
    for i in 0..nx {
        for j in 0..ny {
            for k in 0..nz - 1 {
                let a = f[at(i, j, k)];
                let b = f[at(i, j, k + 1)];
                if (a < 0.0) == (b < 0.0) {
                    continue;
                }
                let t = (a as f64) / ((a - b) as f64);
                let p = [
                    lo.x + res * i as f64,
                    lo.y + res * j as f64,
                    lo.z + res * (k as f64 + t),
                ];
                if i == 0 || j == 0 || i > cnx - 1 || j > cny - 1 {
                    continue;
                }
                let cells = [cid(i - 1, j - 1, k), cid(i, j - 1, k), cid(i, j, k), cid(i - 1, j, k)];
                for c in cells.iter() {
                    acc[*c][0] += p[0];
                    acc[*c][1] += p[1];
                    acc[*c][2] += p[2];
                    cnt[*c] += 1;
                }
                quads.push((cells, [i, j, k]));
            }
        }
    }

    let mut vid = vec![u32::MAX; ncell];
    let mut verts: Vec<[f64; 3]> = Vec::new();
    for c in 0..ncell {
        if cnt[c] > 0 {
            let n = cnt[c] as f64;
            vid[c] = verts.len() as u32;
            verts.push([acc[c][0] / n, acc[c][1] / n, acc[c][2] / n]);
        }
    }

    // 朝向由场梯度决定：梯度指向外（F 负为内），四边形法向与之同向即为正。
    let grad = |i: usize, j: usize, k: usize| -> [f64; 3] {
        let ip = (i + 1).min(nx - 1);
        let im = i.saturating_sub(1);
        let jp = (j + 1).min(ny - 1);
        let jm = j.saturating_sub(1);
        let kp = (k + 1).min(nz - 1);
        let km = k.saturating_sub(1);
        [
            (f[at(ip, j, k)] - f[at(im, j, k)]) as f64,
            (f[at(i, jp, k)] - f[at(i, jm, k)]) as f64,
            (f[at(i, j, kp)] - f[at(i, j, km)]) as f64,
        ]
    };

    let mut tris: Vec<[u32; 3]> = Vec::with_capacity(quads.len() * 2);
    for (cells, base) in quads {
        let a = vid[cells[0]];
        let b = vid[cells[1]];
        let c = vid[cells[2]];
        let d = vid[cells[3]];
        if a == u32::MAX || b == u32::MAX || c == u32::MAX || d == u32::MAX {
            continue;
        }
        let p0 = verts[a as usize];
        let p1 = verts[b as usize];
        let p2 = verts[c as usize];
        let g = grad(base[0], base[1], base[2]);
        let e1 = [p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]];
        let e2 = [p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]];
        let nrm = [
            e1[1] * e2[2] - e1[2] * e2[1],
            e1[2] * e2[0] - e1[0] * e2[2],
            e1[0] * e2[1] - e1[1] * e2[0],
        ];
        let dot = nrm[0] * g[0] + nrm[1] * g[1] + nrm[2] * g[2];
        if dot < 0.0 {
            tris.push([a, c, b]);
            tris.push([a, d, c]);
        } else {
            tris.push([a, b, c]);
            tris.push([a, c, d]);
        }
    }
    (verts, tris)
}
