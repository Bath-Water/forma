//! 语法分析：Pratt 解析器，语法为 Python 的一个严格子集（SPEC §3）。

use crate::err::{FErr, R};
use crate::lexer::{lex, Tk, Token};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug)]
pub enum Expr {
    Num(f64, Option<String>),
    Str(String),
    Name(String),
    List(Vec<Expr>),
    Call { name: String, args: Vec<Expr>, kws: Vec<(String, Expr)>, line: u32 },
    Meth { obj: Box<Expr>, name: String, args: Vec<Expr>, kws: Vec<(String, Expr)>, line: u32 },
    Bin { op: String, l: Box<Expr>, r: Box<Expr> },
    Un { op: String, x: Box<Expr> },
}

#[derive(Clone, Debug)]
pub struct Bind {
    pub name: String,
    pub expr: Expr,
    pub line: u32,
    pub doc: Option<String>,
    pub trail: Option<String>,
}

#[derive(Clone, Debug)]
pub enum Stmt {
    Bind(Bind),
    Assert { cond: Expr, msg: Option<String>, line: u32 },
    Export { name: String, msg: Option<String>, line: u32 },
}

#[derive(Clone, Debug)]
pub struct Program {
    pub version: String,
    pub units: String,
    pub res: Option<f64>,
    pub tol: Option<f64>,
    pub stmts: Vec<Stmt>,
}

fn infix_bp(op: &str) -> Option<(u8, u8)> {
    match op {
        "or" => Some((1, 2)),
        "and" => Some((2, 3)),
        "==" | "!=" | "<" | "<=" | ">" | ">=" => Some((3, 4)),
        "&" => Some((5, 6)),
        "+" | "-" => Some((6, 7)),
        "*" | "/" | "%" => Some((8, 9)),
        "**" => Some((10, 10)),
        _ => None,
    }
}

const POSTFIX_BP: u8 = 12;
const UNARY_BP: u8 = 9;

pub struct Parser {
    toks: Vec<Token>,
    pos: usize,
    depth: i32,
    comments: BTreeMap<u32, String>,
    code_lines: BTreeSet<u32>,
}

impl Parser {
    pub fn new(src: &str) -> R<Self> {
        let lx = lex(src)?;
        Ok(Parser {
            toks: lx.toks,
            pos: 0,
            depth: 0,
            comments: lx.comments,
            code_lines: lx.code_lines,
        })
    }

    fn skip_nl(&mut self) {
        while self.pos < self.toks.len() && matches!(self.toks[self.pos].tk, Tk::Newline) {
            self.pos += 1;
        }
    }

    fn peek(&self) -> &Token {
        &self.toks[self.pos.min(self.toks.len() - 1)]
    }

    fn bump(&mut self) -> Token {
        if self.depth > 0 {
            self.skip_nl();
        }
        let t = self.toks[self.pos.min(self.toks.len() - 1)].clone();
        if self.pos < self.toks.len() {
            self.pos += 1;
        }
        t
    }

    fn at_op(&self, op: &str) -> bool {
        matches!(&self.peek().tk, Tk::Op(o) if *o == op)
    }

    fn at_ident(&self, w: &str) -> bool {
        matches!(&self.peek().tk, Tk::Ident(s) if s == w)
    }

    fn expect_op(&mut self, op: &'static str, why: &str) -> R<Token> {
        if self.at_op(op) {
            Ok(self.bump())
        } else {
            let t = self.peek().clone();
            Err(FErr::at("E_SYNTAX", t.line, t.col, format!("期望 {:?}，实际是 {:?}", op, tok_str(&t.tk)))
                .hint(why))
        }
    }

    fn expect_ident(&mut self, why: &str) -> R<String> {
        let t = self.bump();
        match t.tk {
            Tk::Ident(s) => Ok(s),
            other => Err(FErr::at("E_SYNTAX", t.line, t.col, format!("期望标识符，实际是 {:?}", tok_str(&other)))
                .hint(why)),
        }
    }

    // ------------------------------------------------------------ 程序
    pub fn parse(&mut self) -> R<Program> {
        self.skip_nl();
        let mut prog = Program {
            version: "0.1".into(),
            units: "mm".into(),
            res: None,
            tol: None,
            stmts: Vec::new(),
        };
        if !self.at_ident("forma") {
            let t = self.peek().clone();
            return Err(FErr::at("E_SYNTAX", t.line, t.col, "文件必须以 'forma <版本>' 开头")
                .hint("第一行写 forma 0.1"));
        }
        self.bump();
        let v = self.bump();
        let ver = match v.tk {
            Tk::Num(n, _) => format!("{}", n),
            _ => return Err(FErr::at("E_SYNTAX", v.line, v.col, "版本号必须是数字").hint("例如 forma 0.1")),
        };
        if !(ver == "0.1" || ver == "0") {
            return Err(FErr::at("E_VERSION", v.line, v.col, format!("不支持的 Forma 版本 {}", ver))
                .hint("本实现仅支持 0.1"));
        }
        prog.version = "0.1".into();
        self.end_stmt()?;

        loop {
            self.skip_nl();
            if matches!(self.peek().tk, Tk::Eof) {
                break;
            }
            if self.at_ident("units") {
                self.bump();
                let u = self.expect_ident("units 后跟 mm / cm / m / um / in / ft")?;
                if crate::lexer::unit_scale(&u).map(|x| x.0) != Some("len") {
                    return Err(FErr::at("E_UNIT", 0, 0, format!("不支持的单位 {:?}", u))
                        .hint("取 mm / cm / m / um / in / ft"));
                }
                prog.units = u;
                self.end_stmt()?;
                continue;
            }
            if self.at_ident("res") {
                self.bump();
                let t = self.bump();
                match t.tk {
                    Tk::Num(n, _) => prog.res = Some(n),
                    _ => return Err(FErr::at("E_SYNTAX", t.line, t.col, "res 后跟数值").hint("例如 res 0.5")),
                }
                self.end_stmt()?;
                continue;
            }
            if self.at_ident("tol") {
                self.bump();
                let t = self.bump();
                match t.tk {
                    Tk::Num(n, _) => prog.tol = Some(n),
                    _ => return Err(FErr::at("E_SYNTAX", t.line, t.col, "tol 后跟数值").hint("例如 tol 0.02")),
                }
                self.end_stmt()?;
                continue;
            }
            if self.at_ident("assert") {
                let at = self.bump();
                let cond = self.parse_expr(0)?;
                let mut msg = None;
                if self.at_op(",") {
                    self.bump();
                    let t = self.bump();
                    match t.tk {
                        Tk::Str(s) => msg = Some(s),
                        _ => {
                            return Err(FErr::at("E_SYNTAX", t.line, t.col, "assert 的消息必须是字符串")
                                .hint("例如 assert x < 10, \"说明\""))
                        }
                    }
                }
                prog.stmts.push(Stmt::Assert { cond, msg, line: at.line });
                self.end_stmt()?;
                continue;
            }
            if self.at_ident("export") {
                let at = self.bump();
                let name = self.expect_ident("export 后跟零件名")?;
                let mut msg = None;
                if self.at_op(",") {
                    self.bump();
                    let t = self.bump();
                    match t.tk {
                        Tk::Str(s) => msg = Some(s),
                        _ => return Err(FErr::at("E_SYNTAX", t.line, t.col, "export 的消息必须是字符串")),
                    }
                }
                prog.stmts.push(Stmt::Export { name, msg, line: at.line });
                self.end_stmt()?;
                continue;
            }
            if self.at_ident("import") {
                let at = self.bump();
                let t = self.bump();
                if !matches!(t.tk, Tk::Str(_)) {
                    return Err(FErr::at("E_SYNTAX", t.line, t.col, "import 后跟文件路径字符串")
                        .hint("例如 import \"parts/shaft.forma\" as shaft"));
                }
                if self.at_ident("as") {
                    self.bump();
                    let _ = self.expect_ident("as 后跟名字")?;
                }
                return Err(FErr::at("E_IMPORT", at.line, at.col, "Rust 实现暂不支持 import（v0.2 草案）")
                    .hint("用 Python 参考实现打开该文件，或把零件直接写进当前文件"));
            }
            // 赋值
            let t = self.peek().clone();
            if let Tk::Ident(name) = &t.tk {
                if self.toks.get(self.pos + 1).map(|x| matches!(&x.tk, Tk::Op("="))).unwrap_or(false) {
                    let name = name.clone();
                    self.bump(); // name
                    self.bump(); // =
                    let expr = self.parse_expr(0)?;
                    let doc = self.doc_above(t.line);
                    let trail = self.comments.get(&t.line).cloned();
                    prog.stmts.push(Stmt::Bind(Bind { name, expr, line: t.line, doc, trail }));
                    self.end_stmt()?;
                    continue;
                }
                return Err(FErr::at("E_SYNTAX", t.line, t.col, format!("语句只能以 '名字 = 表达式' 开始，实际是 {:?}", name))
                    .hint("若是赋值请补上 '='；顶层不允许独立表达式"));
            }
            return Err(FErr::at("E_SYNTAX", t.line, t.col, "无法解析的语句").hint("删除该行或改成赋值语句"));
        }
        Ok(prog)
    }

    fn doc_above(&self, line: u32) -> Option<String> {
        let mut parts: Vec<String> = Vec::new();
        let mut l = line as i64 - 1;
        while l >= 1 {
            if let Some(c) = self.comments.get(&(l as u32)) {
                if !self.code_lines.contains(&(l as u32)) {
                    // 分隔线（只有 - = * ~ _）视为区块边界，不算文档
                    if is_separator(c) {
                        break;
                    }
                    parts.insert(0, c.clone());
                    l -= 1;
                    continue;
                }
            }
            break;
        }
        if parts.is_empty() {
            None
        } else {
            Some(parts.join(" "))
        }
    }

    fn end_stmt(&mut self) -> R<()> {
        if matches!(self.peek().tk, Tk::Eof) {
            return Ok(());
        }
        if matches!(self.peek().tk, Tk::Newline) {
            self.pos += 1;
            return Ok(());
        }
        let t = self.peek().clone();
        Err(FErr::at("E_SYNTAX", t.line, t.col, "一行只能有一条语句")
            .hint(format!("在 {:?} 之前换行", tok_str(&t.tk))))
    }

    // ------------------------------------------------------------ 表达式
    pub fn parse_expr(&mut self, rbp: u8) -> R<Expr> {
        let t = self.bump();
        let mut lhs = self.nud(t)?;
        loop {
            let t = self.peek().clone();
            // 后缀方法调用
            if matches!(&t.tk, Tk::Op(".")) {
                if POSTFIX_BP <= rbp {
                    break;
                }
                self.bump();
                let name = self.expect_ident("点后必须是方法名")?;
                let (args, kws) = self.args()?;
                lhs = Expr::Meth { obj: Box::new(lhs), name, args, kws, line: t.line };
                continue;
            }
            let opname = match &t.tk {
                Tk::Op(o) => o.to_string(),
                Tk::Ident(w) if w == "and" || w == "or" => w.clone(),
                _ => break,
            };
            if let Some((lbp, rbp2)) = infix_bp(&opname) {
                if lbp <= rbp {
                    break;
                }
                self.bump();
                let rhs = self.parse_expr(rbp2)?;
                lhs = Expr::Bin { op: opname, l: Box::new(lhs), r: Box::new(rhs) };
                continue;
            }
            break;
        }
        Ok(lhs)
    }

    fn nud(&mut self, t: Token) -> R<Expr> {
        match t.tk {
            Tk::Num(n, u) => Ok(Expr::Num(n, u)),
            Tk::Str(s) => Ok(Expr::Str(s)),
            Tk::Ident(w) => {
                if w == "not" {
                    let x = self.parse_expr(2)?;
                    return Ok(Expr::Un { op: "not".into(), x: Box::new(x) });
                }
                if matches!(w.as_str(), "forma" | "units" | "res" | "tol" | "assert" | "export" | "and" | "or") {
                    return Err(FErr::at("E_SYNTAX", t.line, t.col, format!("关键字 {:?} 不能作表达式", w))
                        .hint("换个变量名"));
                }
                if self.at_op("(") {
                    let (args, kws) = self.args()?;
                    return Ok(Expr::Call { name: w, args, kws, line: t.line });
                }
                Ok(Expr::Name(w))
            }
            Tk::Op("-") | Tk::Op("+") => {
                let op = if matches!(&t.tk, Tk::Op("-")) { "-" } else { "+" };
                let x = self.parse_expr(UNARY_BP)?;
                Ok(Expr::Un { op: op.into(), x: Box::new(x) })
            }
            Tk::Op("(") => {
                self.depth += 1;
                let e = self.parse_expr(0)?;
                self.depth -= 1;
                self.expect_op(")", "括号未闭合")?;
                Ok(e)
            }
            Tk::Op("[") => {
                self.depth += 1;
                let mut items = Vec::new();
                self.skip_nl();
                if !self.at_op("]") {
                    loop {
                        items.push(self.parse_expr(0)?);
                        self.skip_nl();
                        if self.at_op(",") {
                            self.bump();
                            self.skip_nl();
                            if self.at_op("]") {
                                break; // 允许尾随逗号
                            }
                        } else {
                            break;
                        }
                    }
                }
                self.depth -= 1;
                self.expect_op("]", "列表未闭合")?;
                Ok(Expr::List(items))
            }
            other => Err(FErr::at("E_SYNTAX", t.line, t.col, format!("此处不能出现 {:?}", tok_str(&other)))
                .hint("检查是否少了逗号、括号或运算符")),
        }
    }

    fn args(&mut self) -> R<(Vec<Expr>, Vec<(String, Expr)>)> {
        self.expect_op("(", "函数调用需要括号")?;
        self.depth += 1;
        let mut args = Vec::new();
        let mut kws: Vec<(String, Expr)> = Vec::new();
        self.skip_nl();
        if !self.at_op(")") {
            loop {
                let is_kw = match (&self.peek().tk, self.toks.get(self.pos + 1).map(|t| &t.tk)) {
                    (Tk::Ident(_), Some(Tk::Op("="))) => true,
                    _ => false,
                };
                if is_kw {
                    let k = self.expect_ident("关键字参数")?;
                    self.bump(); // =
                    if kws.iter().any(|(n, _)| *n == k) {
                        return Err(FErr::at("E_ARG", 0, 0, format!("重复的关键字参数 {:?}", k)));
                    }
                    kws.push((k, self.parse_expr(0)?));
                } else {
                    args.push(self.parse_expr(0)?);
                }
                self.skip_nl();
                if self.at_op(",") {
                    self.bump();
                    self.skip_nl();
                    if self.at_op(")") {
                        break; // 允许尾随逗号
                    }
                    continue;
                }
                break;
            }
        }
        self.depth -= 1;
        self.expect_op(")", "括号未闭合")?;
        Ok((args, kws))
    }
}

fn is_separator(s: &str) -> bool {
    let t = s.trim();
    // 以 3 个以上分隔符开头（后面可以带区块标题），整行视为分隔线
    t.chars().take_while(|c| matches!(c, '-' | '=' | '*' | '~' | '_')).count() >= 3
}

fn tok_str(t: &Tk) -> String {
    match t {
        Tk::Num(n, u) => match u {
            Some(u) => format!("{}{}", n, u),
            None => format!("{}", n),
        },
        Tk::Ident(s) => s.clone(),
        Tk::Str(s) => format!("\"{}\"", s),
        Tk::Op(o) => o.to_string(),
        Tk::Newline => "\\n".into(),
        Tk::Eof => "<文件结束>".into(),
    }
}

pub fn parse(src: &str) -> R<Program> {
    let mut p = Parser::new(src)?;
    p.parse()
}
