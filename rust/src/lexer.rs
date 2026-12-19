//! 词法分析。

use crate::err::{FErr, R};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug, PartialEq)]
pub enum Tk {
    Num(f64, Option<String>),
    Ident(String),
    Str(String),
    Op(&'static str),
    Newline,
    Eof,
}

#[derive(Clone, Debug)]
pub struct Token {
    pub tk: Tk,
    pub line: u32,
    pub col: u32,
}

pub struct Lexed {
    pub toks: Vec<Token>,
    pub comments: BTreeMap<u32, String>,
    pub code_lines: BTreeSet<u32>,
}

/// 单位表：(类别, 到基准的换算系数)。长度基准 mm，角度基准 deg。
pub fn unit_scale(u: &str) -> Option<(&'static str, f64)> {
    match u {
        "mm" => Some(("len", 1.0)),
        "cm" => Some(("len", 10.0)),
        "m" => Some(("len", 1000.0)),
        "um" => Some(("len", 0.001)),
        "in" => Some(("len", 25.4)),
        "ft" => Some(("len", 304.8)),
        "deg" => Some(("ang", 1.0)),
        "rad" => Some(("ang", 57.29577951308232)),
        _ => None,
    }
}

const OPS2: [&str; 6] = ["**", "==", "!=", "<=", ">=", "&&"];
const OPS1: [&str; 15] = ["+", "-", "*", "/", "%", "&", "<", ">", "=", ".", ",", "(", ")", "[", "]"];

pub fn lex(src: &str) -> R<Lexed> {
    let cs: Vec<char> = src.chars().collect();
    let n = cs.len();
    let mut i = 0usize;
    let mut line = 1u32;
    let mut col = 1u32;
    let mut toks: Vec<Token> = Vec::new();
    let mut comments: BTreeMap<u32, String> = BTreeMap::new();
    let mut code_lines: BTreeSet<u32> = BTreeSet::new();

    macro_rules! push {
        ($tk:expr, $l:expr, $c:expr) => {{
            let tk__ = $tk;
            if !matches!(tk__, Tk::Newline) {
                code_lines.insert($l);
            }
            toks.push(Token { tk: tk__, line: $l, col: $c });
        }};
    }

    while i < n {
        let c = cs[i];
        // BOM 与普通空白一律跳过（对编辑器友好；规范仍要求 UTF-8 无 BOM）
        if c == ' ' || c == '\t' || c == '\r' || c == '\u{feff}' {
            i += 1;
            col += 1;
            continue;
        }
        if c == '\n' {
            push!(Tk::Newline, line, col);
            i += 1;
            line += 1;
            col = 1;
            continue;
        }
        if c == '#' {
            let (l, st) = (line, i);
            while i < n && cs[i] != '\n' {
                i += 1;
                col += 1;
            }
            let text: String = cs[st + 1..i].iter().collect();
            let text = text.trim().to_string();
            let e = comments.entry(l).or_default();
            if !e.is_empty() {
                e.push(' ');
            }
            e.push_str(&text);
            continue;
        }
        if c.is_ascii_digit() || (c == '.' && i + 1 < n && cs[i + 1].is_ascii_digit()) {
            let (l, cl, st) = (line, col, i);
            while i < n && (cs[i].is_ascii_digit() || cs[i] == '_') {
                i += 1;
                col += 1;
            }
            if i < n && cs[i] == '.' && i + 1 < n && cs[i + 1].is_ascii_digit() {
                i += 1;
                col += 1;
                while i < n && cs[i].is_ascii_digit() {
                    i += 1;
                    col += 1;
                }
            }
            if i < n && (cs[i] == 'e' || cs[i] == 'E') {
                let mut k = i + 1;
                if k < n && (cs[k] == '+' || cs[k] == '-') {
                    k += 1;
                }
                if k < n && cs[k].is_ascii_digit() {
                    let adv = k - i;
                    i = k;
                    col += adv as u32;
                    while i < n && cs[i].is_ascii_digit() {
                        i += 1;
                        col += 1;
                    }
                }
            }
            let text: String = cs[st..i].iter().filter(|c| **c != '_').collect();
            let v: f64 = text.parse().unwrap_or(f64::NAN);
            // 单位后缀必须紧贴数字
            let mut j = i;
            while j < n && cs[j].is_ascii_alphabetic() {
                j += 1;
            }
            let mut unit: Option<String> = None;
            if j > i {
                let word: String = cs[i..j].iter().collect();
                if unit_scale(&word).is_none() {
                    return Err(FErr::at("E_UNIT", l, cl, format!("未知单位后缀 {:?}", word))
                        .hint("可用单位：mm cm m um in ft deg rad"));
                }
                col += (j - i) as u32;
                i = j;
                unit = Some(word);
            }
            push!(Tk::Num(v, unit), l, cl);
            continue;
        }
        if c.is_alphabetic() || c == '_' {
            let (l, cl, st) = (line, col, i);
            while i < n && (cs[i].is_alphanumeric() || cs[i] == '_') {
                i += 1;
                col += 1;
            }
            let word: String = cs[st..i].iter().collect();
            push!(Tk::Ident(word), l, cl);
            continue;
        }
        if c == '"' || c == '\'' {
            let (l, cl) = (line, col);
            let q = c;
            i += 1;
            col += 1;
            let st = i;
            while i < n && cs[i] != q {
                if cs[i] == '\n' {
                    return Err(FErr::at("E_SYNTAX", l, cl, "字符串未闭合").hint(format!("补上结尾的 {}", q)));
                }
                i += 1;
                col += 1;
            }
            if i >= n {
                return Err(FErr::at("E_SYNTAX", l, cl, "字符串未闭合").hint(format!("补上结尾的 {}", q)));
            }
            let text: String = cs[st..i].iter().collect();
            i += 1;
            col += 1;
            push!(Tk::Str(text), l, cl);
            continue;
        }
        let mut matched = false;
        if i + 1 < n {
            let two: String = cs[i..i + 2].iter().collect();
            for op in OPS2.iter() {
                if *op == two.as_str() {
                    push!(Tk::Op(op), line, col);
                    i += 2;
                    col += 2;
                    matched = true;
                    break;
                }
            }
        }
        if matched {
            continue;
        }
        for op in OPS1.iter() {
            if op.chars().next().unwrap() == c {
                push!(Tk::Op(op), line, col);
                i += 1;
                col += 1;
                matched = true;
                break;
            }
        }
        if matched {
            continue;
        }
        let hint = if (c as u32) > 127 {
            "检查是否用了全角标点（，：（））或中文引号"
        } else {
            "删除该字符"
        };
        return Err(FErr::at("E_SYNTAX", line, col, format!("无法识别的字符 {:?}", c)).hint(hint));
    }
    push!(Tk::Eof, line, col);
    Ok(Lexed { toks, comments, code_lines })
}
