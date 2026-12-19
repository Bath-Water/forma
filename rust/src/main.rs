//! forma 命令行：check / outline / build / diff / fmt（SPEC §10）。

mod err;
mod eval;
mod geom;
mod lexer;
mod mesh;
mod out;
mod parser;

use err::{FErr, R};
use eval::{Ev, Val};
use std::fs;
use std::process::exit;

const USAGE: &str = "forma 0.1 —— 以程序表达几何的 CAD 格式

用法:
  forma check   <file> [--json]                解析 + 求值 + 跑断言
  forma outline <file> [--json]                输出语义摘要（给模型读）
  forma build   <file> --out <dir> [--formats stl,3mf,png]
  forma diff    <a> <b> [--json]               语义差异
  forma fmt     <file> [--write]               规范化
";

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.is_empty() {
        print!("{}", USAGE);
        exit(0);
    }
    let code = match run(&args) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("{}", e);
            match e.code {
                "E_IO" => 3,
                _ => 2,
            }
        }
    };
    exit(code);
}

fn flag(args: &[String], f: &str) -> bool {
    args.iter().any(|a| a == f)
}

fn opt(args: &[String], name: &str) -> Option<String> {
    let mut it = args.iter();
    while let Some(a) = it.next() {
        if a == name {
            return it.next().cloned();
        }
        if let Some(v) = a.strip_prefix(&format!("{}=", name)) {
            return Some(v.to_string());
        }
    }
    None
}

fn positional(args: &[String]) -> Vec<String> {
    let mut out = Vec::new();
    let mut skip = false;
    for a in args.iter() {
        if skip {
            skip = false;
            continue;
        }
        if a == "--out" || a == "--formats" {
            skip = true;
            continue;
        }
        if a.starts_with('-') {
            continue;
        }
        out.push(a.clone());
    }
    out
}

fn load(path: &str) -> R<String> {
    fs::read_to_string(path).map_err(|e| FErr::new("E_IO", format!("读文件失败 {}: {}", path, e)))
}

fn run(args: &[String]) -> R<i32> {
    let cmd = args[0].as_str();
    let pos = positional(&args[1..]);
    match cmd {
        "check" => {
            let path = pos.first().ok_or_else(|| FErr::new("E_ARG", "缺少文件名"))?;
            let src = load(path)?;
            let mut ev = eval::evaluate(&src)?;
            let results = ev.check()?;
            let json = flag(args, "--json");
            let mut fails = 0;
            if json {
                let mut items = Vec::new();
                for r in &results {
                    let actual = match (r.lhs, r.rhs) {
                        (Some(a), Some(b)) => format!("{{\"lhs\":{:.4},\"rhs\":{:.4}}}", a, b),
                        _ => "null".to_string(),
                    };
                    items.push(format!(
                        "{{\"line\":{},\"text\":\"{}\",\"ok\":{},\"actual\":{}{}}}",
                        r.line,
                        err::esc(&r.text),
                        r.ok,
                        actual,
                        match &r.msg {
                            Some(m) => format!(",\"message\":\"{}\"", err::esc(m)),
                            None => String::new(),
                        }
                    ));
                    if !r.ok {
                        fails += 1;
                    }
                }
                println!(
                    "{{\"ok\":{},\"file\":\"{}\",\"hash\":\"{}\",\"errors\":[],\"asserts\":[{}]}}",
                    fails == 0,
                    err::esc(path),
                    ev.model.hash(),
                    items.join(",")
                );
            } else {
                println!("{}  hash={}", path, ev.model.hash());
                for r in &results {
                    let mark = if r.ok { "PASS" } else { "FAIL" };
                    let mut line = format!("  [{}] line {:>3}  {}", mark, r.line, r.text);
                    if let (Some(a), Some(b)) = (r.lhs, r.rhs) {
                        line.push_str(&format!("   ({} vs {})", fmt_num(a), fmt_num(b)));
                    }
                    if let Some(m) = &r.msg {
                        line.push_str(&format!("   # {}", m));
                    }
                    if let Some(e) = &r.err {
                        line.push_str(&format!("   ! {}", e));
                    }
                    println!("{}", line);
                    if !r.ok {
                        fails += 1;
                    }
                }
                if results.is_empty() {
                    println!("  （没有断言）");
                }
            }
            Ok(if fails > 0 { 1 } else { 0 })
        }
        "outline" => {
            let path = pos.first().ok_or_else(|| FErr::new("E_ARG", "缺少文件名"))?;
            let src = load(path)?;
            let mut ev = eval::evaluate(&src)?;
            let _ = ev.check();
            if flag(args, "--json") {
                println!("{}", outline_json(path, &ev));
            } else {
                print!("{}", outline_text(path, &ev));
            }
            Ok(0)
        }
        "build" => {
            let path = pos.first().ok_or_else(|| FErr::new("E_ARG", "缺少文件名"))?;
            let outdir = opt(args, "--out").unwrap_or_else(|| ".".to_string());
            let formats = opt(args, "--formats").unwrap_or_else(|| "stl,3mf,png".to_string());
            fs::create_dir_all(&outdir).map_err(|e| FErr::new("E_IO", format!("创建目录失败: {}", e)))?;
            let src = load(path)?;
            let mut ev = eval::evaluate(&src)?;
            let _ = ev.check();
            let roots: Vec<(String, geom::Node)> = ev
                .model
                .roots()
                .iter()
                .map(|(n, node)| (n.to_string(), (*node).clone()))
                .collect();
            if roots.is_empty() {
                return Err(FErr::new("E_EMPTY", "模型里没有可输出的实体"));
            }
            let stem = std::path::Path::new(path)
                .file_stem()
                .map(|s| s.to_string_lossy().to_string())
                .unwrap_or_else(|| "part".to_string());
            for (name, node) in &roots {
                let base = if roots.len() == 1 { stem.clone() } else { name.clone() };
                let m = mesh::build(node, ev.model.program.res, ev.model.tol)?;
                let (lo, hi) = node.bounds();
                for f in formats.split(',') {
                    let f = f.trim();
                    let p = format!("{}/{}.{}", outdir, base, f);
                    match f {
                        "stl" => out::write_stl(&p, &m)
                            .map_err(|e| FErr::new("E_IO", format!("写 STL 失败: {}", e)))?,
                        "3mf" => out::write_3mf(&p, &m, &base)
                            .map_err(|e| FErr::new("E_IO", format!("写 3MF 失败: {}", e)))?,
                        "obj" => out::write_obj(&p, &m)
                            .map_err(|e| FErr::new("E_IO", format!("写 OBJ 失败: {}", e)))?,
                        "png" => out::write_png_mesh(&p, &m, 520)?,
                        other => {
                            return Err(FErr::new("E_ARG", format!("未知导出格式 {:?}", other))
                                .hint("可用：stl / 3mf / obj / png"))
                        }
                    }
                }
                println!(
                    "{{\"part\":\"{}\",\"volume\":{:.3},\"vol_abs\":{:.3},\"area\":{:.3},\"triangles\":{},\"res\":{:.4},\"bbox\":[[{:.3},{:.3},{:.3}],[{:.3},{:.3},{:.3}]],\"hash\":\"{}\"}}",
                    name,
                    m.volume,
                    m.vol_abs,
                    m.area,
                    m.tris.len(),
                    m.res,
                    lo.x, lo.y, lo.z, hi.x, hi.y, hi.z,
                    ev.model.hash()
                );
            }
            Ok(0)
        }
        "diff" => {
            if pos.len() < 2 {
                return Err(FErr::new("E_ARG", "diff 需要两个文件"));
            }
            let a = eval::evaluate(&load(&pos[0])?)?;
            let b = eval::evaluate(&load(&pos[1])?)?;
            let (text, changed) = diff_models(&a, &b);
            if flag(args, "--json") {
                println!("{{\"changed\":{},\"diffs\":[{}]}}", changed, text);
            } else if text.is_empty() {
                println!("两个模型的语义结构相同");
            } else {
                for line in text.lines() {
                    println!("{}", line);
                }
            }
            Ok(0)
        }
        "fmt" => {
            let path = pos.first().ok_or_else(|| FErr::new("E_ARG", "缺少文件名"))?;
            let src = load(path)?;
            let _ = parser::parse(&src)?;
            let norm = normalize(&src);
            if flag(args, "--write") {
                fs::write(path, &norm).map_err(|e| FErr::new("E_IO", format!("写回失败: {}", e)))?;
                println!("{} 已规范化", path);
            } else {
                print!("{}", norm);
            }
            Ok(0)
        }
        "--help" | "-h" | "help" => {
            print!("{}", USAGE);
            Ok(0)
        }
        other => Err(FErr::new("E_ARG", format!("未知命令 {:?}", other)).hint("check / outline / build / diff / fmt")),
    }
}

fn normalize(src: &str) -> String {
    let mut out: Vec<String> = Vec::new();
    let mut blank = 0;
    for line in src.lines() {
        let t = line.trim_end().to_string();
        if t.is_empty() {
            blank += 1;
            if blank > 1 {
                continue;
            }
        } else {
            blank = 0;
        }
        out.push(t);
    }
    let mut s = out.join("\n");
    while s.ends_with('\n') {
        s.pop();
    }
    s.push('\n');
    s
}

fn fmt_num(v: f64) -> String {
    if v.fract() == 0.0 && v.abs() < 1e15 {
        format!("{}", v as i64)
    } else {
        let s = format!("{:.4}", v);
        s.trim_end_matches('0').trim_end_matches('.').to_string()
    }
}

fn outline_text(path: &str, ev: &Ev) -> String {
    let m = &ev.model;
    let mut s = String::new();
    s.push_str(&format!(
        "{}  forma {}  units={}  tol={}  hash={}\n",
        path,
        m.program.version,
        m.units,
        fmt_num(m.tol),
        m.hash()
    ));
    let params = m.params();
    s.push_str(&format!("# params ({})\n", params.len()));
    for (name, v, _) in &params {
        let doc = m.docs.get(*name).map(|d| format!("   # {}", d)).unwrap_or_default();
        s.push_str(&format!("  {} = {}{}\n", name, fmt_num(*v), doc));
    }
    let feats = m.features();
    s.push_str(&format!("# features ({})\n", feats.len()));
    for (name, node) in &feats {
        let (lo, hi) = node.bounds();
        let doc = m.docs.get(*name).map(|d| format!("   # {}", d)).unwrap_or_default();
        s.push_str(&format!(
            "  {:<10} {}   size=[{}, {}, {}]{}\n",
            name,
            node.summary(),
            fmt_num(hi.x - lo.x),
            fmt_num(hi.y - lo.y),
            fmt_num(hi.z - lo.z),
            doc
        ));
    }
    let n_asserts = m
        .program
        .stmts
        .iter()
        .filter(|st| matches!(st, parser::Stmt::Assert { .. }))
        .count();
    if n_asserts > 0 {
        s.push_str(&format!("# asserts ({})\n", n_asserts));
        for a in &m.asserts {
            s.push_str(&format!("  line {:<3} {}\n", a.line, a.text));
        }
    }
    let roots = m.roots();
    s.push_str(&format!(
        "# roots: {}\n",
        roots.iter().map(|(n, _)| *n).collect::<Vec<_>>().join(", ")
    ));
    s
}

fn outline_json(path: &str, ev: &Ev) -> String {
    let m = &ev.model;
    let mut params = Vec::new();
    for (name, v, _) in m.params() {
        params.push(format!("{{\"name\":\"{}\",\"value\":{}}}", err::esc(name), v));
    }
    let mut feats = Vec::new();
    for (name, node) in m.features() {
        let (lo, hi) = node.bounds();
        feats.push(format!(
            "{{\"name\":\"{}\",\"summary\":\"{}\",\"size\":[{:.3},{:.3},{:.3}],\"bbox_min\":[{:.3},{:.3},{:.3}]}}",
            err::esc(name),
            err::esc(&node.summary()),
            hi.x - lo.x,
            hi.y - lo.y,
            hi.z - lo.z,
            lo.x,
            lo.y,
            lo.z
        ));
    }
    let mut asserts = Vec::new();
    for a in &m.asserts {
        asserts.push(format!(
            "{{\"line\":{},\"text\":\"{}\",\"ok\":{}}}",
            a.line,
            err::esc(&a.text),
            a.ok
        ));
    }
    format!(
        "{{\"format\":\"forma\",\"version\":\"{}\",\"file\":\"{}\",\"units\":\"{}\",\"hash\":\"{}\",\"params\":[{}],\"features\":[{}],\"asserts\":[{}],\"roots\":[{}]}}",
        m.program.version,
        err::esc(path),
        m.units,
        m.hash(),
        params.join(","),
        feats.join(","),
        asserts.join(","),
        m.roots()
            .iter()
            .map(|(n, _)| format!("\"{}\"", err::esc(n)))
            .collect::<Vec<_>>()
            .join(",")
    )
}

fn diff_models(a: &Ev, b: &Ev) -> (String, usize) {
    let mut items: Vec<String> = Vec::new();
    let mut changed = 0usize;
    for (name, va, _) in a.model.params() {
        if let Some(Val::Num(vb)) = b.model.get(name) {
            if (va - vb).abs() > 1e-12 {
                items.push(format!(
                    "{{\"kind\":\"param\",\"name\":\"{}\",\"from\":{},\"to\":{}}}",
                    err::esc(name),
                    va,
                    vb
                ));
                changed += 1;
            }
        } else {
            items.push(format!("{{\"kind\":\"param_removed\",\"name\":\"{}\"}}", err::esc(name)));
            changed += 1;
        }
    }
    for (name, vb, _) in b.model.params() {
        if !a.model.values.iter().any(|(n, _)| n == name) {
            items.push(format!("{{\"kind\":\"param_added\",\"name\":\"{}\",\"to\":{}}}", err::esc(name), vb));
            changed += 1;
        }
    }
    for (name, na) in a.model.features() {
        match b.model.get(name) {
            Some(Val::Solid(nb)) => {
                if na.sig() != nb.sig() {
                    items.push(format!(
                        "{{\"kind\":\"feature\",\"name\":\"{}\",\"from\":\"{}\",\"to\":\"{}\"}}",
                        err::esc(name),
                        err::esc(&na.summary()),
                        err::esc(&nb.summary())
                    ));
                    changed += 1;
                }
            }
            _ => {
                items.push(format!("{{\"kind\":\"feature_removed\",\"name\":\"{}\"}}", err::esc(name)));
                changed += 1;
            }
        }
    }
    for (name, _) in b.model.features() {
        if !a.model.values.iter().any(|(n, _)| n == name) {
            items.push(format!("{{\"kind\":\"feature_added\",\"name\":\"{}\"}}", err::esc(name)));
            changed += 1;
        }
    }
    (items.join("\n"), changed)
}
