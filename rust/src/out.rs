//! 输出层：哈希、STL / 3MF / OBJ、PNG 渲染。零外部依赖。

use crate::err::R;
use crate::geom::V3;
use crate::mesh::MeshData;
use std::io::Write;

// ---------------------------------------------------------------- SHA-256
const K: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

pub fn sha256_hex(data: &[u8]) -> String {
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ];
    let mut msg = data.to_vec();
    let bitlen = (data.len() as u64).wrapping_mul(8);
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bitlen.to_be_bytes());

    for chunk in msg.chunks(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([chunk[4 * i], chunk[4 * i + 1], chunk[4 * i + 2], chunk[4 * i + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh) =
            (h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = hh
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(t1);
            d = c;
            c = b;
            b = a;
            a = t1.wrapping_add(t2);
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }
    let mut s = String::new();
    for v in h {
        s.push_str(&format!("{:08x}", v));
    }
    s
}

pub fn crc32(data: &[u8]) -> u32 {
    let mut crc: u32 = 0xffff_ffff;
    for b in data {
        crc ^= *b as u32;
        for _ in 0..8 {
            let mask = (crc & 1).wrapping_neg();
            crc = (crc >> 1) ^ (0xedb8_8320 & mask);
        }
    }
    !crc
}

fn adler32(data: &[u8]) -> u32 {
    let (mut a, mut b) = (1u32, 0u32);
    for x in data {
        a = (a + *x as u32) % 65521;
        b = (b + a) % 65521;
    }
    (b << 16) | a
}

// ---------------------------------------------------------------- PNG
fn png_chunk(out: &mut Vec<u8>, typ: &[u8; 4], data: &[u8]) {
    out.extend_from_slice(&(data.len() as u32).to_be_bytes());
    let mut body = Vec::with_capacity(4 + data.len());
    body.extend_from_slice(typ);
    body.extend_from_slice(data);
    out.extend_from_slice(&body);
    out.extend_from_slice(&crc32(&body).to_be_bytes());
}

pub fn write_png(path: &str, w: u32, h: u32, rgb: &[u8]) -> std::io::Result<()> {
    let mut raw = Vec::with_capacity((w as usize * 3 + 1) * h as usize);
    for y in 0..h {
        raw.push(0u8);
        let st = (y as usize * w as usize) * 3;
        raw.extend_from_slice(&rgb[st..st + w as usize * 3]);
    }
    // zlib 流：stored 块（无压缩，但完全自洽）
    let mut z: Vec<u8> = vec![0x78, 0x01];
    let mut off = 0usize;
    while off < raw.len() {
        let n = (raw.len() - off).min(65535);
        let last = off + n >= raw.len();
        z.push(if last { 1 } else { 0 });
        z.extend_from_slice(&(n as u16).to_le_bytes());
        z.extend_from_slice(&(!(n as u16)).to_le_bytes());
        z.extend_from_slice(&raw[off..off + n]);
        off += n;
    }
    z.extend_from_slice(&adler32(&raw).to_be_bytes());

    let mut out: Vec<u8> = vec![0x89, b'P', b'N', b'G', 0x0d, 0x0a, 0x1a, 0x0a];
    let mut ihdr = Vec::new();
    ihdr.extend_from_slice(&w.to_be_bytes());
    ihdr.extend_from_slice(&h.to_be_bytes());
    ihdr.extend_from_slice(&[8, 2, 0, 0, 0]);
    png_chunk(&mut out, b"IHDR", &ihdr);
    png_chunk(&mut out, b"IDAT", &z);
    png_chunk(&mut out, b"IEND", &[]);
    let mut fh = std::fs::File::create(path)?;
    fh.write_all(&out)?;
    Ok(())
}

// ---------------------------------------------------------------- 网格导出
pub fn write_stl(path: &str, m: &MeshData) -> std::io::Result<()> {
    let mut out: Vec<u8> = Vec::with_capacity(84 + m.tris.len() * 50);
    let mut head = b"forma binary stl".to_vec();
    head.resize(80, b' ');
    out.extend_from_slice(&head);
    out.extend_from_slice(&(m.tris.len() as u32).to_le_bytes());
    for t in &m.tris {
        let a = V3::new(m.verts[t[0] as usize][0], m.verts[t[0] as usize][1], m.verts[t[0] as usize][2]);
        let b = V3::new(m.verts[t[1] as usize][0], m.verts[t[1] as usize][1], m.verts[t[1] as usize][2]);
        let c = V3::new(m.verts[t[2] as usize][0], m.verts[t[2] as usize][1], m.verts[t[2] as usize][2]);
        let n = b.sub(a).cross(c.sub(a)).norm();
        for v in [n, a, b, c] {
            out.extend_from_slice(&(v.x as f32).to_le_bytes());
            out.extend_from_slice(&(v.y as f32).to_le_bytes());
            out.extend_from_slice(&(v.z as f32).to_le_bytes());
        }
        out.extend_from_slice(&0u16.to_le_bytes());
    }
    let mut fh = std::fs::File::create(path)?;
    fh.write_all(&out)?;
    Ok(())
}

pub fn write_obj(path: &str, m: &MeshData) -> std::io::Result<()> {
    let mut s = String::with_capacity(m.verts.len() * 32 + m.tris.len() * 20);
    s.push_str("# forma export\n");
    for v in &m.verts {
        s.push_str(&format!("v {:.4} {:.4} {:.4}\n", v[0], v[1], v[2]));
    }
    for t in &m.tris {
        s.push_str(&format!("f {} {} {}\n", t[0] + 1, t[1] + 1, t[2] + 1));
    }
    std::fs::write(path, s)
}

// ---------------------------------------------------------------- 3MF (zip store)
pub struct ZipItem {
    pub name: String,
    pub data: Vec<u8>,
}

pub fn write_zip(path: &str, items: &[ZipItem]) -> std::io::Result<()> {
    let mut out: Vec<u8> = Vec::new();
    let mut central: Vec<u8> = Vec::new();
    for it in items {
        let crc = crc32(&it.data);
        let off = out.len() as u32;
        let name = it.name.as_bytes();
        out.extend_from_slice(&0x04034b50u32.to_le_bytes());
        out.extend_from_slice(&20u16.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(&crc.to_le_bytes());
        out.extend_from_slice(&(it.data.len() as u32).to_le_bytes());
        out.extend_from_slice(&(it.data.len() as u32).to_le_bytes());
        out.extend_from_slice(&(name.len() as u16).to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(name);
        out.extend_from_slice(&it.data);

        central.extend_from_slice(&0x02014b50u32.to_le_bytes());
        central.extend_from_slice(&20u16.to_le_bytes());
        central.extend_from_slice(&20u16.to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes());
        central.extend_from_slice(&crc.to_le_bytes());
        central.extend_from_slice(&(it.data.len() as u32).to_le_bytes());
        central.extend_from_slice(&(it.data.len() as u32).to_le_bytes());
        central.extend_from_slice(&(name.len() as u16).to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes());
        central.extend_from_slice(&0u32.to_le_bytes());
        central.extend_from_slice(&off.to_le_bytes());
        central.extend_from_slice(name);
    }
    let cd_off = out.len() as u32;
    out.extend_from_slice(&central);
    out.extend_from_slice(&0x06054b50u32.to_le_bytes());
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&(items.len() as u16).to_le_bytes());
    out.extend_from_slice(&(items.len() as u16).to_le_bytes());
    out.extend_from_slice(&(central.len() as u32).to_le_bytes());
    out.extend_from_slice(&cd_off.to_le_bytes());
    out.extend_from_slice(&0u16.to_le_bytes());
    let mut fh = std::fs::File::create(path)?;
    fh.write_all(&out)?;
    Ok(())
}

pub fn write_3mf(path: &str, m: &MeshData, name: &str) -> std::io::Result<()> {
    let mut model = String::with_capacity(m.verts.len() * 48 + m.tris.len() * 40);
    model.push_str("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n");
    model.push_str("<model unit=\"millimeter\" xmlns=\"http://schemas.microsoft.com/3dmanufacturing/core/2015/02\">\n");
    model.push_str("<metadata name=\"Title\">");
    model.push_str(&xml_esc(name));
    model.push_str("</metadata>\n<resources><object id=\"1\" type=\"model\"><mesh><vertices>\n");
    for v in &m.verts {
        model.push_str(&format!("<vertex x=\"{:.5}\" y=\"{:.5}\" z=\"{:.5}\"/>\n", v[0], v[1], v[2]));
    }
    model.push_str("</vertices><triangles>\n");
    for t in &m.tris {
        model.push_str(&format!("<triangle v1=\"{}\" v2=\"{}\" v3=\"{}\"/>\n", t[0], t[1], t[2]));
    }
    model.push_str("</triangles></mesh></object></resources>\n<build><item objectid=\"1\"/></build>\n</model>\n");

    let ct = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\"><Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/><Default Extension=\"model\" ContentType=\"application/vnd.ms-package.3dmanufacturing-3dmodel+xml\"/></Types>";
    let rels = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Target=\"/3D/3dmodel.model\" Id=\"rel0\" Type=\"http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel\"/></Relationships>";
    let items = vec![
        ZipItem { name: "[Content_Types].xml".into(), data: ct.as_bytes().to_vec() },
        ZipItem { name: "_rels/.rels".into(), data: rels.as_bytes().to_vec() },
        ZipItem { name: "3D/3dmodel.model".into(), data: model.into_bytes() },
    ];
    write_zip(path, &items)
}

fn xml_esc(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

// ---------------------------------------------------------------- 渲染
struct View {
    fwd: V3,
    right: V3,
    up: V3,
}

fn views() -> [View; 3] {
    let mk = |f: V3, up_hint: V3| -> View {
        let fwd = f.norm();
        let right = up_hint.cross(fwd).norm();
        let up = fwd.cross(right).norm();
        View { fwd, right, up }
    };
    [
        mk(V3::new(0.72, -1.0, 0.55), V3::new(0.0, 0.0, 1.0)),
        mk(V3::new(0.0, -1.0, 0.0), V3::new(0.0, 0.0, 1.0)),
        mk(V3::new(0.0, 0.0, 1.0), V3::new(0.0, 1.0, 0.0)),
    ]
}

/// 三视图拼版渲染，返回 RGB 缓冲。
pub fn render_panels(m: &MeshData, panel: u32) -> (u32, u32, Vec<u8>) {
    let gap = 6u32;
    let (w, h) = (panel * 3 + gap * 2, panel);
    let mut buf = vec![255u8; (w * h * 3) as usize];
    for (vi, v) in views().iter().enumerate() {
        let ox = vi as u32 * (panel + gap);
        let pan = render_one(m, v, panel);
        for y in 0..panel {
            let dst = ((y * w + ox) * 3) as usize;
            let src = (y * panel * 3) as usize;
            buf[dst..dst + (panel * 3) as usize].copy_from_slice(&pan[src..src + (panel * 3) as usize]);
        }
    }
    (w, h, buf)
}

fn render_one(m: &MeshData, view: &View, panel: u32) -> Vec<u8> {
    let ss = 2u32;
    let w = panel * ss;
    let h = panel * ss;
    let mut img = vec![250u8; (w * h * 3) as usize];
    let mut zbuf = vec![f32::NEG_INFINITY; (w * h) as usize];

    let n = m.verts.len();
    let mut sx = vec![0f32; n];
    let mut sy = vec![0f32; n];
    let mut sz = vec![0f32; n];
    let mut mnx = f64::INFINITY;
    let mut mny = f64::INFINITY;
    let mut mxx = f64::NEG_INFINITY;
    let mut mxy = f64::NEG_INFINITY;
    for (i, p) in m.verts.iter().enumerate() {
        let p = V3::new(p[0], p[1], p[2]);
        let a = p.dot(view.right);
        let b = p.dot(view.up);
        sx[i] = a as f32;
        sy[i] = b as f32;
        sz[i] = p.dot(view.fwd) as f32;
        mnx = mnx.min(a);
        mny = mny.min(b);
        mxx = mxx.max(a);
        mxy = mxy.max(b);
    }
    let ext = (mxx - mnx).max(mxy - mny).max(1e-9);
    let margin = 0.06;
    let scale = ((w as f64) * (1.0 - 2.0 * margin)) / ext;
    let cx = (mnx + mxx) * 0.5;
    let cy = (mny + mxy) * 0.5;
    for i in 0..n {
        let px = (sx[i] as f64 - cx) * scale + (w as f64) * 0.5;
        let py = (h as f64) * 0.5 - (sy[i] as f64 - cy) * scale;
        sx[i] = px as f32;
        sy[i] = py as f32;
    }

    let light = view.fwd.add(V3::new(0.25, 0.30, 0.45)).norm();
    let base = [176.0f64, 186.0f64, 196.0f64];

    for t in &m.tris {
        let (i0, i1, i2) = (t[0] as usize, t[1] as usize, t[2] as usize);
        let p0 = V3::new(m.verts[i0][0], m.verts[i0][1], m.verts[i0][2]);
        let p1 = V3::new(m.verts[i1][0], m.verts[i1][1], m.verts[i1][2]);
        let p2 = V3::new(m.verts[i2][0], m.verts[i2][1], m.verts[i2][2]);
        let nrm = p1.sub(p0).cross(p2.sub(p0)).norm();
        let lam = nrm.dot(light).abs();
        let sh = 0.30 + 0.70 * lam;
        let col = [
            (base[0] * sh).clamp(0.0, 255.0) as u8,
            (base[1] * sh).clamp(0.0, 255.0) as u8,
            (base[2] * sh).clamp(0.0, 255.0) as u8,
        ];
        let (x0, y0) = (sx[i0], sy[i0]);
        let (x1, y1) = (sx[i1], sy[i1]);
        let (x2, y2) = (sx[i2], sy[i2]);
        let minx = x0.min(x1).min(x2).floor().max(0.0) as i32;
        let maxx = x0.max(x1).max(x2).ceil().min((w - 1) as f32) as i32;
        let miny = y0.min(y1).min(y2).floor().max(0.0) as i32;
        let maxy = y0.max(y1).max(y2).ceil().min((h - 1) as f32) as i32;
        let area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
        if area.abs() < 1e-9 {
            continue;
        }
        let inv = 1.0 / area;
        for py in miny..=maxy {
            for px in minx..=maxx {
                let fx = px as f32 + 0.5;
                let fy = py as f32 + 0.5;
                let w0 = ((x1 - fx) * (y2 - fy) - (x2 - fx) * (y1 - fy)) * inv;
                let w1 = ((x2 - fx) * (y0 - fy) - (x0 - fx) * (y2 - fy)) * inv;
                let w2 = ((x0 - fx) * (y1 - fy) - (x1 - fx) * (y0 - fy)) * inv;
                if w0 < 0.0 || w1 < 0.0 || w2 < 0.0 {
                    continue;
                }
                let z = w0 * sz[i0] + w1 * sz[i1] + w2 * sz[i2];
                let idx = (py as u32 * w + px as u32) as usize;
                if z > zbuf[idx] {
                    zbuf[idx] = z;
                    let o = idx * 3;
                    img[o] = col[0];
                    img[o + 1] = col[1];
                    img[o + 2] = col[2];
                }
            }
        }
    }

    // 降采样
    let mut out = vec![255u8; (panel * panel * 3) as usize];
    for y in 0..panel {
        for x in 0..panel {
            let mut acc = [0u32; 3];
            for dy in 0..ss {
                for dx in 0..ss {
                    let idx = (((y * ss + dy) * w) + (x * ss + dx)) as usize * 3;
                    acc[0] += img[idx] as u32;
                    acc[1] += img[idx + 1] as u32;
                    acc[2] += img[idx + 2] as u32;
                }
            }
            let k = (ss * ss) as u32;
            let o = ((y * panel + x) * 3) as usize;
            out[o] = (acc[0] / k) as u8;
            out[o + 1] = (acc[1] / k) as u8;
            out[o + 2] = (acc[2] / k) as u8;
        }
    }
    out
}

pub fn write_png_mesh(path: &str, m: &MeshData, panel: u32) -> R<()> {
    let (w, h, buf) = render_panels(m, panel);
    write_png(path, w, h, &buf).map_err(|e| crate::err::FErr::new("E_IO", format!("写 PNG 失败: {}", e)))
}
