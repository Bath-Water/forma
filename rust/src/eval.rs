//! 求值器：语法树 → 语义模型（参数 / 特征 / 断言）。

use crate::err::{FErr, R};
use crate::geom::{self, mirror_matrix, rot_matrix, Node, V3};
use crate::lexer::unit_scale;
use crate::mesh::{self, MeshData};
use crate::parser::{Bind, Expr, Program, Stmt};
use std::collections::HashMap;

const NMESH: usize = 64;

#[derive(Clone, Debug)]
pub enum Val {
    Num(f64),
    List(Vec<Val>),
    Solid(Node),
    Str(String),
    Bool(bool),
    Nil,
}

impl Val {
    pub fn type_name(&self) -> &'static str {
        match self {
            Val::Num(_) => "数值",
            Val::List(_) => "列表/向量",
            Val::Solid(_) => "实体(Solid)",
            Val::Str(_) => "字符串",
            Val::Bool(_) => "布尔值",
            Val::Nil => "空",
        }
    }
}

// ---------------------------------------------------------------- 取值辅助
pub fn as_num(v: &Val, line: u32) -> R<f64> {
    match v {
        Val::Num(n) => Ok(*n),
        _ => Err(FErr::at("E_TYPE", line, 0, format!("这里需要数值，收到 {}", v.type_name()))
            .hint("尺寸写成数字或参数名，例如 40 或 L/2")),
    }
}

pub fn as_solid(v: &Val, line: u32) -> R<Node> {
    match v {
        Val::Solid(n) => Ok(n.clone()),
        _ => Err(FErr::at("E_TYPE", line, 0, format!("这里需要实体，收到 {}", v.type_name()))
            .hint("实体来自 box/cyl/prism/revolve 或以它们为基础的 + - &")),
    }
}

pub fn as_bool(v: &Val, line: u32) -> R<bool> {
    match v {
        Val::Bool(b) => Ok(*b),
        _ => Err(FErr::at("E_TYPE", line, 0, format!("这里需要条件（布尔值），收到 {}", v.type_name()))
            .hint("断言里用比较或 near(a, b, rel=…)")),
    }
}

pub fn as_nums(v: &Val, line: u32) -> R<Vec<f64>> {
    match v {
        Val::List(items) => {
            let mut out = Vec::with_capacity(items.len());
            for it in items {
                out.push(as_num(it, line)?);
            }
            Ok(out)
        }
        Val::Num(n) => Ok(vec![*n]),
        _ => Err(FErr::at("E_TYPE", line, 0, format!("这里需要向量，收到 {}", v.type_name()))
            .hint("写成 [x, y, z]")),
    }
}

pub fn as_vec3(v: &Val, line: u32) -> R<[f64; 3]> {
    let a = as_nums(v, line)?;
    if a.len() != 3 {
        return Err(FErr::at("E_TYPE", line, 0, format!("需要 3 个分量，收到 {} 个", a.len()))
            .hint("写成 [x, y, z]"));
    }
    Ok([a[0], a[1], a[2]])
}

fn as_pts(v: &Val, line: u32) -> R<Vec<(f64, f64)>> {
    match v {
        Val::List(items) => {
            let mut out = Vec::with_capacity(items.len());
            for it in items {
                let p = as_nums(it, line)?;
                if p.len() != 2 {
                    return Err(FErr::at("E_TYPE", line, 0, "轮廓点必须是 [x, y]")
                        .hint("写成 [[0,0], [10,0], [10,5]]"));
                }
                out.push((p[0], p[1]));
            }
            Ok(out)
        }
        _ => Err(FErr::at("E_TYPE", line, 0, "轮廓必须是点列表")
            .hint("写成 [[0,0], [10,0], [10,5]]")),
    }
}

// ---------------------------------------------------------------- 参数绑定
pub enum Spec {
    Req(&'static str),
    Opt(&'static str, f64),
    Any(&'static str),
}

impl Spec {
    fn name(&self) -> &'static str {
        match self {
            Spec::Req(n) | Spec::Opt(n, _) | Spec::Any(n) => n,
        }
    }
    fn default(&self) -> Val {
        match self {
            Spec::Req(_) => Val::Nil,
            Spec::Opt(_, v) => Val::Num(*v),
            Spec::Any(_) => Val::Nil,
        }
    }
}

pub struct Binds {
    pub m: HashMap<&'static str, Val>,
}

impl Binds {
    pub fn get(&self, k: &str) -> &Val {
        self.m.get(k).expect("bind invariant")
    }
    pub fn num(&self, k: &str, line: u32) -> R<f64> {
        as_num(self.get(k), line)
    }
    pub fn solid(&self, k: &str, line: u32) -> R<Node> {
        as_solid(self.get(k), line)
    }
    pub fn is_nil(&self, k: &str) -> bool {
        matches!(self.get(k), Val::Nil)
    }
}

pub fn bind(fname: &str, args: &[Val], kws: &[(String, Val)], spec: &[Spec], line: u32) -> R<Binds> {
    let names: Vec<&'static str> = spec.iter().map(|s| s.name()).collect();
    if args.len() > spec.len() {
        return Err(FErr::at("E_ARITY", line, 0, format!("{}() 最多接受 {} 个位置参数，收到 {}", fname, spec.len(), args.len()))
            .hint(format!("可用参数：{}", names.join(", "))));
    }
    let mut m: HashMap<&'static str, Val> = HashMap::new();
    for (i, v) in args.iter().enumerate() {
        m.insert(names[i], v.clone());
    }
    for (k, v) in kws {
        if !names.iter().any(|n| n == k) {
            let sug = closest(k, &names);
            return Err(FErr::at("E_ARG", line, 0, format!("{}() 没有参数 {:?}", fname, k)).hint(match sug {
                Some(s) => format!("是不是 {:?}？", s),
                None => format!("可用参数：{}", names.join(", ")),
            }));
        }
        let key = *names.iter().find(|n| **n == k.as_str()).unwrap();
        if m.contains_key(key) {
            return Err(FErr::at("E_ARG", line, 0, format!("{}() 的 {:?} 被重复赋值", fname, k)));
        }
        m.insert(key, v.clone());
    }
    let mut missing: Vec<&str> = Vec::new();
    for s in spec {
        let n = s.name();
        if !m.contains_key(n) {
            match s {
                Spec::Req(n2) => missing.push(n2),
                _ => {
                    m.insert(n, s.default());
                }
            }
        }
    }
    if !missing.is_empty() {
        return Err(FErr::at("E_ARITY", line, 0, format!("{}() 缺少参数：{}", fname, missing.join(", ")))
            .hint(format!("写成 {}({})", fname, names.iter().map(|n| format!("{}=...", n)).collect::<Vec<_>>().join(", "))));
    }
    Ok(Binds { m })
}

pub fn closest<'a>(name: &str, cands: &[&'a str]) -> Option<&'a str> {
    let mut best: Option<(&'a str, usize)> = None;
    for c in cands {
        let d = lev(name, c);
        if d * 3 <= name.len().max(c.len()) + 2 {
            if best.map(|(_, bd)| d < bd).unwrap_or(true) {
                best = Some((c, d));
            }
        }
    }
    best.map(|(c, _)| c)
}

fn lev(a: &str, b: &str) -> usize {
    let a: Vec<char> = a.chars().collect();
    let b: Vec<char> = b.chars().collect();
    let mut prev: Vec<usize> = (0..=b.len()).collect();
    let mut cur = vec![0usize; b.len() + 1];
    for i in 1..=a.len() {
        cur[0] = i;
        for j in 1..=b.len() {
            let cost = if a[i - 1] == b[j - 1] { 0 } else { 1 };
            cur[j] = (prev[j] + 1).min(cur[j - 1] + 1).min(prev[j - 1] + cost);
        }
        std::mem::swap(&mut prev, &mut cur);
    }
    prev[b.len()]
}

// ---------------------------------------------------------------- 结果
#[derive(Clone, Debug)]
pub struct AssertResult {
    pub line: u32,
    pub text: String,
    pub ok: bool,
    pub msg: Option<String>,
    pub lhs: Option<f64>,
    pub rhs: Option<f64>,
    pub err: Option<String>,
}

pub struct Model {
    pub program: Program,
    pub values: Vec<(String, Val)>,
    pub asserts: Vec<AssertResult>,
    pub exports: Vec<String>,
    pub units: String,
    pub res: Option<f64>,
    pub tol: f64,
    pub mesh_cache: HashMap<String, MeshData>,
    pub tags: HashMap<String, String>,
    /// 语句上方的注释（设计意图），是模型上下文的一部分
    pub docs: HashMap<String, String>,
}

impl Model {
    pub fn get(&self, name: &str) -> Option<&Val> {
        self.values.iter().find(|(n, _)| n == name).map(|(_, v)| v)
    }
    pub fn params(&self) -> Vec<(&str, f64, Option<&str>)> {
        let mut out = Vec::new();
        for (n, v) in &self.values {
            if let Val::Num(x) = v {
                out.push((n.as_str(), *x, None));
            }
        }
        out
    }
    pub fn features(&self) -> Vec<(&str, &Node)> {
        let mut out = Vec::new();
        for (n, v) in &self.values {
            if let Val::Solid(node) = v {
                out.push((n.as_str(), node));
            }
        }
        out
    }
    pub fn roots(&self) -> Vec<(&str, &Node)> {
        if !self.exports.is_empty() {
            let mut out = Vec::new();
            for e in &self.exports {
                if let Some(Val::Solid(n)) = self.get(e) {
                    out.push((e.as_str(), n));
                }
            }
            return out;
        }
        match self.features().last() {
            Some((n, node)) => vec![(*n, *node)],
            None => vec![],
        }
    }
    pub fn hash(&self) -> String {
        let mut s = String::from("forma/0.1\n");
        s.push_str(&format!("units={}\n", self.units));
        for (n, v) in &self.values {
            match v {
                Val::Solid(node) => s.push_str(&format!("{}={}\n", n, node.sig())),
                Val::Num(x) => s.push_str(&format!("{}={:?}\n", n, x)),
                _ => {}
            }
        }
        crate::out::sha256_hex(s.as_bytes())[..16].to_string()
    }
}

// ---------------------------------------------------------------- 求值器
pub struct Ev {
    pub model: Model,
    env: HashMap<String, Val>,
}

impl Ev {
    pub fn new(program: Program) -> R<Self> {
        let units = program.units.clone();
        let tol = program.tol.unwrap_or(0.02);
        Ok(Ev {
            model: Model {
                program,
                values: Vec::new(),
                asserts: Vec::new(),
                exports: Vec::new(),
                units,
                res: None,
                tol,
                mesh_cache: HashMap::new(),
                tags: HashMap::new(),
                docs: HashMap::new(),
            },
            env: HashMap::new(),
        })
    }

    fn unit_factor(&self) -> f64 {
        unit_scale(&self.model.units).map(|x| x.1).unwrap_or(1.0)
    }

    pub fn run(&mut self) -> R<()> {
        self.env.insert("pi".into(), Val::Num(std::f64::consts::PI));
        self.env.insert("e".into(), Val::Num(std::f64::consts::E));
        let stmts = self.model.program.stmts.clone();
        for st in &stmts {
            match st {
                Stmt::Bind(b) => self.exec_bind(b)?,
                Stmt::Export { name, .. } => {
                    if !self.env.contains_key(name) {
                        return Err(FErr::new("E_NAME", format!("export 引用了未定义的名字 {:?}", name))
                            .hint(format!("先写 {} = ...", name)));
                    }
                    self.model.exports.push(name.clone());
                }
                Stmt::Assert { .. } => {}
            }
        }
        self.model.res = self.model.program.res;
        Ok(())
    }

    fn exec_bind(&mut self, b: &Bind) -> R<()> {
        if self.env.contains_key(&b.name) {
            return Err(FErr::at("E_NAME", b.line, 0, format!("名字 {:?} 重复定义", b.name))
                .hint("改名或删除前一处定义"));
        }
        let v = self.eval(&b.expr)?;
        if let Some(d) = &b.doc {
            self.model.docs.insert(b.name.clone(), d.clone());
        }
        self.env.insert(b.name.clone(), v.clone());
        self.model.values.push((b.name.clone(), v));
        Ok(())
    }

    // -- 表达式
    pub fn eval(&mut self, e: &Expr) -> R<Val> {
        match e {
            Expr::Num(v, unit) => {
                let f = match unit {
                    None => 1.0,
                    Some(u) => {
                        let (kind, k) = unit_scale(u).unwrap();
                        if kind == "len" {
                            k / self.unit_factor()
                        } else {
                            k
                        }
                    }
                };
                Ok(Val::Num(v * f))
            }
            Expr::Str(s) => Ok(Val::Str(s.clone())),
            Expr::List(items) => {
                let mut out = Vec::with_capacity(items.len());
                for it in items {
                    out.push(self.eval(it)?);
                }
                Ok(Val::List(out))
            }
            Expr::Name(n) => self.lookup(n, 0),
            Expr::Un { op, x } => {
                let v = self.eval(x)?;
                match op.as_str() {
                    "not" => Ok(Val::Bool(!as_bool(&v, 0)?)),
                    "-" => Ok(Val::Num(-as_num(&v, 0)?)),
                    _ => Ok(v),
                }
            }
            Expr::Bin { op, l, r } => self.binop(op, l, r),
            Expr::Call { name, args, kws, line } => {
                let mut av = Vec::with_capacity(args.len());
                for a in args {
                    av.push(self.eval(a)?);
                }
                let mut kv = Vec::with_capacity(kws.len());
                for (k, v) in kws {
                    kv.push((k.clone(), self.eval(v)?));
                }
                self.call(name, &av, &kv, *line)
            }
            Expr::Meth { obj, name, args, kws, line } => {
                let ov = self.eval(obj)?;
                let mut av = Vec::with_capacity(args.len());
                for a in args {
                    av.push(self.eval(a)?);
                }
                let mut kv = Vec::with_capacity(kws.len());
                for (k, v) in kws {
                    kv.push((k.clone(), self.eval(v)?));
                }
                self.method(ov, name, &av, &kv, *line)
            }
        }
    }

    fn lookup(&self, name: &str, line: u32) -> R<Val> {
        if let Some(v) = self.env.get(name) {
            return Ok(v.clone());
        }
        let names: Vec<&str> = self.env.keys().map(|s| s.as_str()).collect();
        let hint = match closest(name, &names) {
            Some(s) => format!("是不是 {:?}？", s),
            None => "先用 名字 = 表达式 定义它".to_string(),
        };
        Err(FErr::at("E_NAME", line, 0, format!("未定义的名字 {:?}", name)).hint(hint))
    }

    fn binop(&mut self, op: &str, l: &Expr, r: &Expr) -> R<Val> {
        match op {
            "and" => {
                let a = as_bool(&self.eval(l)?, 0)?;
                let b = as_bool(&self.eval(r)?, 0)?;
                return Ok(Val::Bool(a && b));
            }
            "or" => {
                let a = as_bool(&self.eval(l)?, 0)?;
                let b = as_bool(&self.eval(r)?, 0)?;
                return Ok(Val::Bool(a || b));
            }
            _ => {}
        }
        let lv = self.eval(l)?;
        let rv = self.eval(r)?;
        if matches!(op, "==" | "!=" | "<" | "<=" | ">" | ">=") {
            return self.compare(op, &lv, &rv);
        }
        match op {
            "+" | "-" | "&" => {
                if let (Val::Solid(a), Val::Solid(b)) = (&lv, &rv) {
                    let node = match op {
                        "+" => {
                            let mut items = match a {
                                Node::Union(v) => v.clone(),
                                _ => vec![a.clone()],
                            };
                            match b {
                                Node::Union(v) => items.extend(v.clone()),
                                _ => items.push(b.clone()),
                            }
                            Node::Union(items)
                        }
                        "-" => Node::Diff(Box::new(a.clone()), Box::new(b.clone())),
                        _ => Node::Inter(Box::new(a.clone()), Box::new(b.clone())),
                    };
                    return Ok(Val::Solid(node));
                }
                if matches!(lv, Val::Solid(_)) || matches!(rv, Val::Solid(_)) {
                    return Err(FErr::new(
                        "E_TYPE",
                        format!("{} 两侧必须都是实体（收到 {} 和 {}）", op, lv.type_name(), rv.type_name()),
                    )
                    .hint("实体与数值的运算请用 offset(s, d) / shell(s, t) / 基元参数"));
                }
                if matches!(lv, Val::List(_)) || matches!(rv, Val::List(_)) {
                    let a = as_nums(&lv, 0)?;
                    let b = as_nums(&rv, 0)?;
                    if a.len() != b.len() {
                        return Err(FErr::new("E_TYPE", format!("向量长度不一致：{} vs {}", a.len(), b.len())));
                    }
                    let out: Vec<Val> = a
                        .iter()
                        .zip(b.iter())
                        .map(|(x, y)| Val::Num(if op == "+" { x + y } else { x - y }))
                        .collect();
                    return Ok(Val::List(out));
                }
                let a = as_num(&lv, 0)?;
                let b = as_num(&rv, 0)?;
                Ok(Val::Num(if op == "+" { a + b } else { a - b }))
            }
            "*" => match (&lv, &rv) {
                (Val::List(_), _) => {
                    let a = as_nums(&lv, 0)?;
                    let k = as_num(&rv, 0)?;
                    Ok(Val::List(a.iter().map(|x| Val::Num(x * k)).collect()))
                }
                (_, Val::List(_)) => {
                    let b = as_nums(&rv, 0)?;
                    let k = as_num(&lv, 0)?;
                    Ok(Val::List(b.iter().map(|x| Val::Num(x * k)).collect()))
                }
                _ => Ok(Val::Num(as_num(&lv, 0)? * as_num(&rv, 0)?)),
            },
            "/" => match &lv {
                Val::List(_) => {
                    let a = as_nums(&lv, 0)?;
                    let k = as_num(&rv, 0)?;
                    if k == 0.0 {
                        return Err(FErr::new("E_MATH", "除数为 0"));
                    }
                    Ok(Val::List(a.iter().map(|x| Val::Num(x / k)).collect()))
                }
                _ => {
                    let d = as_num(&rv, 0)?;
                    if d == 0.0 {
                        return Err(FErr::new("E_MATH", "除数为 0"));
                    }
                    Ok(Val::Num(as_num(&lv, 0)? / d))
                }
            },
            "**" => Ok(Val::Num(as_num(&lv, 0)?.powf(as_num(&rv, 0)?))),
            "%" => Ok(Val::Num(as_num(&lv, 0)? % as_num(&rv, 0)?)),
            _ => Err(FErr::new("E_SYNTAX", format!("不支持的运算符 {:?}", op))),
        }
    }

    fn compare(&mut self, op: &str, lv: &Val, rv: &Val) -> R<Val> {
        let ok = match (lv, rv) {
            (Val::Num(a), Val::Num(b)) => match op {
                "==" => a == b,
                "!=" => a != b,
                "<" => a < b,
                "<=" => a <= b,
                ">" => a > b,
                _ => a >= b,
            },
            (Val::Str(a), Val::Str(b)) => match op {
                "==" => a == b,
                "!=" => a != b,
                _ => return Err(FErr::new("E_TYPE", "字符串只支持 == 和 !=")),
            },
            (Val::Bool(a), Val::Bool(b)) => match op {
                "==" => a == b,
                _ => return Err(FErr::new("E_TYPE", "布尔值只支持 ==")),
            },
            _ => {
                return Err(FErr::new(
                    "E_TYPE",
                    format!("无法比较 {} 与 {}", lv.type_name(), rv.type_name()),
                )
                .hint("断言只比较数值；几何量先用 volume()/size() 取出数值"))
            }
        };
        Ok(Val::Bool(ok))
    }

    // -- 函数
    fn call(&mut self, name: &str, args: &[Val], kws: &[(String, Val)], line: u32) -> R<Val> {
        match name {
            "box" => {
                let b = bind(name, args, kws, &[Spec::Req("w"), Spec::Req("d"), Spec::Req("h"), Spec::Opt("r", 0.0)], line)?;
                let (w, d, h) = (b.num("w", line)?, b.num("d", line)?, b.num("h", line)?);
                let r = b.num("r", line)?;
                if w <= 0.0 || d <= 0.0 || h <= 0.0 {
                    return Err(FErr::at("E_GEOM", line, 0, "box 的宽/深/高必须为正"));
                }
                let m = w.min(d).min(h);
                if r < 0.0 || 2.0 * r > m {
                    return Err(FErr::at("E_GEOM", line, 0, format!("box 的圆角 r={} 超出范围", r))
                        .hint(format!("需 0 ≤ 2r ≤ {}（最短边）", m)));
                }
                Ok(Val::Solid(Node::Box { w, d, h, r }))
            }
            "prism" => {
                let b = bind(name, args, kws, &[Spec::Req("pts"), Spec::Req("h"), Spec::Opt("r", 0.0)], line)?;
                let pts0 = as_pts(b.get("pts"), line)?;
                if pts0.len() < 3 {
                    return Err(FErr::at("E_GEOM", line, 0, "prism 轮廓至少需要 3 个点"));
                }
                let mut pts = pts0;
                let a = geom::polygon_area(&pts);
                if a.abs() < 1e-12 {
                    return Err(FErr::at("E_GEOM", line, 0, "prism 轮廓面积为 0"));
                }
                geom::ensure_ccw(&mut pts);
                let h = b.num("h", line)?;
                let r = b.num("r", line)?;
                let inner = if r > 0.0 {
                    match geom::inset_convex(&pts, r) {
                        Some(v) => Some(v),
                        None => {
                            return Err(FErr::at("E_GEOM", line, 0, "r>0 的圆角仅支持凸轮廓（该轮廓为凹多边形）")
                                .hint("拆成多个凸块用 + 合并，或设 r=0"))
                        }
                    }
                } else {
                    None
                };
                Ok(Val::Solid(Node::Prism { pts, h, r, inner }))
            }
            "cyl" | "cylinder" => {
                let b = bind(name, args, kws, &[Spec::Any("r"), Spec::Req("h"), Spec::Any("d")], line)?;
                let r = pick_r(&b, line, "cyl")?;
                let h = b.num("h", line)?;
                let prof = vec![(0.0, -h / 2.0), (r, -h / 2.0), (r, h / 2.0), (0.0, h / 2.0)];
                Ok(Val::Solid(Node::Revolve { prof, r: 0.0, inner: None, kind: "cyl" }))
            }
            "cone" => {
                let b = bind(name, args, kws, &[Spec::Req("r1"), Spec::Opt("r2", 0.0), Spec::Req("h")], line)?;
                let (r1, r2, h) = (b.num("r1", line)?, b.num("r2", line)?, b.num("h", line)?);
                let prof = vec![(0.0, -h / 2.0), (r1, -h / 2.0), (r2, h / 2.0), (0.0, h / 2.0)];
                Ok(Val::Solid(Node::Revolve { prof, r: 0.0, inner: None, kind: "cone" }))
            }
            "sphere" => {
                let b = bind(name, args, kws, &[Spec::Any("r"), Spec::Any("d")], line)?;
                let r = pick_r(&b, line, "sphere")?;
                let mut prof: Vec<(f64, f64)> = Vec::with_capacity(NMESH);
                for i in 0..NMESH {
                    let t = -std::f64::consts::FRAC_PI_2
                        + std::f64::consts::PI * (i as f64) / ((NMESH - 1) as f64);
                    prof.push((r * t.cos(), r * t.sin()));
                }
                prof[0].0 = 0.0;
                prof[NMESH - 1].0 = 0.0;
                Ok(Val::Solid(Node::Revolve { prof, r: 0.0, inner: None, kind: "sphere" }))
            }
            "torus" => {
                let b = bind(name, args, kws, &[Spec::Req("R"), Spec::Req("r")], line)?;
                let big = b.num("R", line)?;
                let small = b.num("r", line)?;
                let mut prof = Vec::with_capacity(NMESH);
                for i in 0..NMESH {
                    let t = 2.0 * std::f64::consts::PI * (i as f64) / (NMESH as f64);
                    prof.push((big + small * t.cos(), small * t.sin()));
                }
                Ok(Val::Solid(Node::Revolve { prof, r: 0.0, inner: None, kind: "torus" }))
            }
            "revolve" => {
                let b = bind(name, args, kws, &[Spec::Req("profile"), Spec::Opt("r", 0.0)], line)?;
                let mut prof = as_pts(b.get("profile"), line)?;
                if prof.len() < 3 {
                    return Err(FErr::at("E_GEOM", line, 0, "revolve 母线至少 3 点"));
                }
                if prof.iter().any(|(r, _)| *r < 0.0) {
                    return Err(FErr::at("E_GEOM", line, 0, "revolve 母线的 rho 不能为负"));
                }
                if geom::polygon_area(&prof) < 0.0 {
                    prof.reverse();
                }
                let r = b.num("r", line)?;
                let inner = if r > 0.0 { geom::inset_convex(&prof, r) } else { None };
                Ok(Val::Solid(Node::Revolve { prof, r, inner, kind: "revolve" }))
            }
            "offset" => {
                let b = bind(name, args, kws, &[Spec::Req("s"), Spec::Req("d")], line)?;
                Ok(Val::Solid(Node::Offset { a: Box::new(b.solid("s", line)?), d: b.num("d", line)? }))
            }
            "shell" => {
                let b = bind(name, args, kws, &[Spec::Req("s"), Spec::Req("t")], line)?;
                Ok(Val::Solid(Node::Shell { a: Box::new(b.solid("s", line)?), t: b.num("t", line)? }))
            }
            "linear" => {
                let b = bind(name, args, kws, &[Spec::Req("s"), Spec::Req("n"), Spec::Req("step")], line)?;
                let s = b.solid("s", line)?;
                let n = b.num("n", line)? as i64;
                let st = as_vec3(b.get("step"), line)?;
                if n < 1 {
                    return Err(FErr::at("E_GEOM", line, 0, "linear 的 n 必须 ≥ 1"));
                }
                let mut items = Vec::new();
                for i in 0..n {
                    let k = i as f64;
                    items.push(Node::Xform {
                        a: Box::new(s.clone()),
                        m: geom::m3_identity(),
                        mi: geom::m3_identity(),
                        t: V3::new(st[0] * k, st[1] * k, st[2] * k),
                        s: 1.0,
                    });
                }
                Ok(Val::Solid(Node::Union(items)))
            }
            "polar" => {
                let b = bind(
                    name,
                    args,
                    kws,
                    &[Spec::Req("s"), Spec::Req("n"), Spec::Opt("r", 0.0), Spec::Opt("phase", 0.0), Spec::Any("axis")],
                    line,
                )?;
                let s = b.solid("s", line)?;
                let n = b.num("n", line)? as i64;
                let rad = b.num("r", line)?;
                let phase = b.num("phase", line)?;
                let axis_v = match b.get("axis") {
                    Val::Str(a) => axis_key(a, line)?,
                    _ => V3::new(0.0, 0.0, 1.0),
                };
                if n < 1 {
                    return Err(FErr::at("E_GEOM", line, 0, "polar 的 n 必须 ≥ 1"));
                }
                let mut items = Vec::new();
                for i in 0..n {
                    let deg = phase + 360.0 * (i as f64) / (n as f64);
                    let m = rot_matrix(axis_v, deg);
                    let base = if rad != 0.0 {
                        Node::Xform {
                            a: Box::new(s.clone()),
                            m: geom::m3_identity(),
                            mi: geom::m3_identity(),
                            t: V3::new(rad, 0.0, 0.0),
                            s: 1.0,
                        }
                    } else {
                        s.clone()
                    };
                    items.push(Node::Xform {
                        a: Box::new(base),
                        m,
                        mi: geom::m3_transpose(&m),
                        t: V3::zero(),
                        s: 1.0,
                    });
                }
                Ok(Val::Solid(Node::Union(items)))
            }
            "mirror" => {
                let b = bind(name, args, kws, &[Spec::Req("s"), Spec::Req("plane")], line)?;
                let s = b.solid("s", line)?;
                let plane = match b.get("plane") {
                    Val::Str(p) => p.clone(),
                    _ => return Err(FErr::at("E_TYPE", line, 0, "mirror 的 plane 要写成 \"yz\" / \"zx\" / \"xy\"")),
                };
                let ax = plane_axis(&plane, line)?;
                let m = mirror_matrix(ax);
                Ok(Val::Solid(Node::Xform {
                    a: Box::new(s),
                    m,
                    mi: m,
                    t: V3::zero(),
                    s: 1.0,
                }))
            }
            "near" => {
                let b = bind(
                    name,
                    args,
                    kws,
                    &[Spec::Req("a"), Spec::Req("b"), Spec::Opt("rel", 0.02), Spec::Opt("abs", 0.0)],
                    line,
                )?;
                let rel = b.num("rel", line)?;
                let ab = b.num("abs", line)?;
                let single = |a: f64, bb: f64| -> bool {
                    let d = (a - bb).abs();
                    d <= ab + rel * a.abs().max(bb.abs())
                };
                match (b.get("a"), b.get("b")) {
                    (Val::List(xs), Val::List(ys)) => {
                        if xs.len() != ys.len() {
                            return Err(FErr::at("E_TYPE", line, 0, "near() 两侧向量长度不一致"));
                        }
                        let mut ok = true;
                        for (x, y) in xs.iter().zip(ys.iter()) {
                            ok &= single(as_num(x, line)?, as_num(y, line)?);
                        }
                        Ok(Val::Bool(ok))
                    }
                    (x, y) => Ok(Val::Bool(single(as_num(x, line)?, as_num(y, line)?))),
                }
            }
            "volume" => {
                let b = bind(name, args, kws, &[Spec::Req("s")], line)?;
                let m = self.mesh_of(&b.solid("s", line)?)?;
                Ok(Val::Num(m.volume))
            }
            "area" => {
                let b = bind(name, args, kws, &[Spec::Req("s")], line)?;
                let m = self.mesh_of(&b.solid("s", line)?)?;
                Ok(Val::Num(m.area))
            }
            "bbox" => {
                let b = bind(name, args, kws, &[Spec::Req("s")], line)?;
                let (lo, hi) = b.solid("s", line)?.bounds();
                Ok(Val::List(vec![
                    Val::List(vec![Val::Num(lo.x), Val::Num(lo.y), Val::Num(lo.z)]),
                    Val::List(vec![Val::Num(hi.x), Val::Num(hi.y), Val::Num(hi.z)]),
                ]))
            }
            "size" => {
                let b = bind(name, args, kws, &[Spec::Req("s")], line)?;
                let (lo, hi) = b.solid("s", line)?.bounds();
                let d = hi.sub(lo);
                Ok(Val::List(vec![Val::Num(d.x), Val::Num(d.y), Val::Num(d.z)]))
            }
            "centroid" => {
                let b = bind(name, args, kws, &[Spec::Req("s")], line)?;
                let m = self.mesh_of(&b.solid("s", line)?)?;
                Ok(Val::List(vec![
                    Val::Num(m.centroid[0]),
                    Val::Num(m.centroid[1]),
                    Val::Num(m.centroid[2]),
                ]))
            }
            "mass" => {
                let b = bind(name, args, kws, &[Spec::Req("s"), Spec::Req("density")], line)?;
                let m = self.mesh_of(&b.solid("s", line)?)?;
                Ok(Val::Num(m.volume / 1000.0 * b.num("density", line)?))
            }
            "sqrt" | "abs" | "floor" | "ceil" | "round" | "sin" | "cos" | "tan" => {
                let b = bind(name, args, kws, &[Spec::Req("x")], line)?;
                let x = b.num("x", line)?;
                let v = match name {
                    "sqrt" => {
                        if x < 0.0 {
                            return Err(FErr::at("E_MATH", line, 0, "sqrt 的参数不能为负"));
                        }
                        x.sqrt()
                    }
                    "abs" => x.abs(),
                    "floor" => x.floor(),
                    "ceil" => x.ceil(),
                    "round" => x.round(),
                    "sin" => x.to_radians().sin(),
                    "cos" => x.to_radians().cos(),
                    _ => x.to_radians().tan(),
                };
                Ok(Val::Num(v))
            }
            "min" | "max" => {
                let mut vals: Vec<f64> = Vec::new();
                for a in args {
                    vals.extend(as_nums(a, line)?);
                }
                if vals.is_empty() {
                    return Err(FErr::at("E_ARITY", line, 0, format!("{}() 至少需要一个参数", name)));
                }
                let mut acc = vals[0];
                for v in &vals[1..] {
                    acc = if name == "min" { acc.min(*v) } else { acc.max(*v) };
                }
                Ok(Val::Num(acc))
            }
            _ => {
                let all = builtin_names();
                let sug = closest(name, &all);
                Err(FErr::at("E_FUNC", line, 0, format!("未知函数 {:?}", name)).hint(match sug {
                    Some(s) => format!("是不是 {:?}？", s),
                    None => "可用函数见 SPEC.md 第 5 节".to_string(),
                }))
            }
        }
    }

    fn mesh_of(&mut self, node: &Node) -> R<MeshData> {
        let key = node.sig();
        if let Some(m) = self.model.mesh_cache.get(&key) {
            return Ok(m.clone());
        }
        let res = self.model.program.res;
        let m = mesh::build(node, res, self.model.tol)?;
        self.model.mesh_cache.insert(key, m.clone());
        Ok(m)
    }

    // -- 方法
    fn method(&mut self, obj: Val, name: &str, args: &[Val], kws: &[(String, Val)], line: u32) -> R<Val> {
        let s = as_solid(&obj, line)?;
        match name {
            "move" | "translate" => {
                let t: V3 = if args.len() == 1 {
                    let a = as_vec3(&args[0], line)?;
                    V3::new(a[0], a[1], a[2])
                } else {
                    let b = bind(name, args, kws, &[Spec::Opt("x", 0.0), Spec::Opt("y", 0.0), Spec::Opt("z", 0.0)], line)?;
                    V3::new(b.num("x", line)?, b.num("y", line)?, b.num("z", line)?)
                };
                Ok(Val::Solid(Node::Xform {
                    a: Box::new(s),
                    m: geom::m3_identity(),
                    mi: geom::m3_identity(),
                    t,
                    s: 1.0,
                }))
            }
            "at" => {
                let t: V3 = if args.len() == 1 {
                    let a = as_vec3(&args[0], line)?;
                    V3::new(a[0], a[1], a[2])
                } else {
                    let b = bind(name, args, kws, &[Spec::Req("x"), Spec::Req("y"), Spec::Req("z")], line)?;
                    V3::new(b.num("x", line)?, b.num("y", line)?, b.num("z", line)?)
                };
                let (lo, _) = s.bounds();
                Ok(Val::Solid(Node::Xform {
                    a: Box::new(s),
                    m: geom::m3_identity(),
                    mi: geom::m3_identity(),
                    t: t.sub(lo),
                    s: 1.0,
                }))
            }
            "center" => {
                let (lo, hi) = s.bounds();
                let c = lo.add(hi).scale(0.5);
                Ok(Val::Solid(Node::Xform {
                    a: Box::new(s),
                    m: geom::m3_identity(),
                    mi: geom::m3_identity(),
                    t: V3::zero().sub(c),
                    s: 1.0,
                }))
            }
            "rot" | "rotate" => {
                let b = bind(name, args, kws, &[Spec::Req("axis"), Spec::Req("deg"), Spec::Any("about")], line)?;
                let axis_v = match b.get("axis") {
                    Val::Str(a) => axis_key(a, line)?,
                    other => {
                        let a = as_vec3(other, line)?;
                        V3::new(a[0], a[1], a[2])
                    }
                };
                let deg = b.num("deg", line)?;
                let m = rot_matrix(axis_v, deg);
                let mi = geom::m3_transpose(&m);
                let base = if b.is_nil("about") {
                    s
                } else {
                    let a = as_vec3(b.get("about"), line)?;
                    Node::Xform {
                        a: Box::new(s),
                        m: geom::m3_identity(),
                        mi: geom::m3_identity(),
                        t: V3::new(-a[0], -a[1], -a[2]),
                        s: 1.0,
                    }
                };
                Ok(Val::Solid(Node::Xform { a: Box::new(base), m, mi, t: V3::zero(), s: 1.0 }))
            }
            "scale" => {
                let b = bind(name, args, kws, &[Spec::Req("f")], line)?;
                let f = b.num("f", line)?;
                if f <= 0.0 {
                    return Err(FErr::at("E_GEOM", line, 0, "scale 的系数必须为正"));
                }
                Ok(Val::Solid(Node::Xform {
                    a: Box::new(s),
                    m: geom::m3_identity(),
                    mi: geom::m3_identity(),
                    t: V3::zero(),
                    s: f,
                }))
            }
            "mirror" => {
                let b = bind(name, args, kws, &[Spec::Req("plane")], line)?;
                let p = match b.get("plane") {
                    Val::Str(p) => p.clone(),
                    _ => return Err(FErr::at("E_TYPE", line, 0, ".mirror() 需要平面名字符串")),
                };
                let ax = plane_axis(&p, line)?;
                let m = mirror_matrix(ax);
                Ok(Val::Solid(Node::Xform { a: Box::new(s), m, mi: m, t: V3::zero(), s: 1.0 }))
            }
            "cut" => {
                let b = bind(name, args, kws, &[Spec::Req("b")], line)?;
                Ok(Val::Solid(Node::Diff(Box::new(s), Box::new(b.solid("b", line)?))))
            }
            "fuse" => {
                let b = bind(name, args, kws, &[Spec::Req("b")], line)?;
                Ok(Val::Solid(Node::Union(vec![s, b.solid("b", line)?])))
            }
            "tag" => {
                let b = bind(name, args, kws, &[Spec::Req("name")], line)?;
                if let Val::Str(t) = b.get("name") {
                    self.model.tags.insert(s.sig(), t.clone());
                }
                Ok(Val::Solid(s))
            }
            _ => {
                let all = method_names();
                let sug = closest(name, &all);
                Err(FErr::at("E_METHOD", line, 0, format!("实体没有方法 {:?}", name)).hint(match sug {
                    Some(x) => format!("是不是 .{}()？", x),
                    None => format!("可用方法：{}", all.join(", ")),
                }))
            }
        }
    }

    // -- 断言
    pub fn check(&mut self) -> R<Vec<AssertResult>> {
        let stmts = self.model.program.stmts.clone();
        let mut out = Vec::new();
        for st in &stmts {
            if let Stmt::Assert { cond, msg, line } = st {
                let mut r = AssertResult {
                    line: *line,
                    text: unparse(cond),
                    ok: false,
                    msg: msg.clone(),
                    lhs: None,
                    rhs: None,
                    err: None,
                };
                match self.eval(cond) {
                    Ok(v) => r.ok = as_bool(&v, *line).unwrap_or(false),
                    Err(e) => {
                        r.err = Some(e.to_string());
                        r.ok = false;
                    }
                }
                if let Expr::Bin { op, l, r: rr } = cond {
                    if matches!(op.as_str(), "<" | "<=" | ">" | ">=" | "==" | "!=") {
                        if let (Ok(a), Ok(b)) = (self.eval(l), self.eval(rr)) {
                            if let (Val::Num(x), Val::Num(y)) = (a, b) {
                                r.lhs = Some(x);
                                r.rhs = Some(y);
                            }
                        }
                    }
                }
                out.push(r);
            }
        }
        self.model.asserts = out.clone();
        Ok(out)
    }
}

fn pick_r(b: &Binds, line: u32, fname: &str) -> R<f64> {
    let has_r = !b.is_nil("r");
    let has_d = !b.is_nil("d");
    if !has_r && !has_d {
        return Err(FErr::at("E_ARITY", line, 0, format!("{} 需要 r= 或 d=", fname))
            .hint(format!("写成 {}(r=10, h=20)", fname)));
    }
    if has_r {
        b.num("r", line)
    } else {
        Ok(b.num("d", line)? / 2.0)
    }
}

fn axis_key(s: &str, line: u32) -> R<V3> {
    match s {
        "x" | "X" => Ok(V3::new(1.0, 0.0, 0.0)),
        "y" | "Y" => Ok(V3::new(0.0, 1.0, 0.0)),
        "z" | "Z" => Ok(V3::new(0.0, 0.0, 1.0)),
        _ => Err(FErr::at("E_ARG", line, 0, format!("未知旋转轴 {:?}", s)).hint("取 'x' / 'y' / 'z' 或向量")),
    }
}

fn plane_axis(s: &str, line: u32) -> R<char> {
    match s {
        "yz" | "x" => Ok('x'),
        "zx" | "xz" | "y" => Ok('y'),
        "xy" | "z" => Ok('z'),
        _ => Err(FErr::at("E_ARG", line, 0, format!("未知镜像平面 {:?}", s)).hint("取 'yz' / 'zx' / 'xy'")),
    }
}

pub fn builtin_names() -> Vec<&'static str> {
    vec![
        "box", "prism", "cyl", "cylinder", "cone", "sphere", "torus", "revolve", "offset", "shell",
        "linear", "polar", "mirror", "near", "volume", "area", "bbox", "size", "centroid", "mass",
        "sqrt", "abs", "floor", "ceil", "round", "sin", "cos", "tan", "min", "max",
    ]
}

pub fn method_names() -> Vec<&'static str> {
    vec![
        "move", "translate", "at", "center", "rot", "rotate", "scale", "mirror", "cut", "fuse", "tag",
    ]
}

pub fn unparse(e: &Expr) -> String {
    match e {
        Expr::Num(v, u) => format!("{}{}", v, u.clone().unwrap_or_default()),
        Expr::Str(s) => format!("\"{}\"", s),
        Expr::Name(n) => n.clone(),
        Expr::List(items) => {
            let inner: Vec<String> = items.iter().map(unparse).collect();
            format!("[{}]", inner.join(", "))
        }
        Expr::Call { name, args, kws, .. } => {
            let mut p: Vec<String> = args.iter().map(unparse).collect();
            for (k, v) in kws {
                p.push(format!("{}={}", k, unparse(v)));
            }
            format!("{}({})", name, p.join(", "))
        }
        Expr::Meth { obj, name, args, kws, .. } => {
            let mut p: Vec<String> = args.iter().map(unparse).collect();
            for (k, v) in kws {
                p.push(format!("{}={}", k, unparse(v)));
            }
            format!("{}.{}({})", unparse(obj), name, p.join(", "))
        }
        Expr::Bin { op, l, r } => format!("({} {} {})", unparse(l), op, unparse(r)),
        Expr::Un { op, x } => format!("{}{}", op, unparse(x)),
    }
}

pub fn evaluate(src: &str) -> R<Ev> {
    let prog = crate::parser::parse(src)?;
    let mut ev = Ev::new(prog)?;
    ev.run()?;
    Ok(ev)
}
