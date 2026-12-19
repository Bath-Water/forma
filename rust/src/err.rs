//! 错误类型：给模型读的错误（code / line / col / hint）。

#[derive(Debug, Clone)]
pub struct FErr {
    pub code: &'static str,
    pub line: u32,
    pub col: u32,
    pub msg: String,
    pub hint: Option<String>,
}

pub type R<T> = Result<T, FErr>;

impl FErr {
    pub fn new(code: &'static str, msg: impl Into<String>) -> Self {
        FErr { code, line: 0, col: 0, msg: msg.into(), hint: None }
    }
    pub fn at(code: &'static str, line: u32, col: u32, msg: impl Into<String>) -> Self {
        FErr { code, line, col, msg: msg.into(), hint: None }
    }
    pub fn hint(mut self, h: impl Into<String>) -> Self {
        self.hint = Some(h.into());
        self
    }
    pub fn json(&self) -> String {
        let hint = match &self.hint {
            Some(h) => format!("\"{}\"", esc(h)),
            None => "null".to_string(),
        };
        format!(
            "{{\"code\":\"{}\",\"line\":{},\"col\":{},\"message\":\"{}\",\"hint\":{}}}",
            self.code,
            self.line,
            self.col,
            esc(&self.msg),
            hint
        )
    }
}

impl std::fmt::Display for FErr {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{} line {}: {}", self.code, self.line, self.msg)?;
        if let Some(h) = &self.hint {
            write!(f, "\n  hint: {}", h)?;
        }
        Ok(())
    }
}

pub fn esc(s: &str) -> String {
    let mut o = String::with_capacity(s.len() + 8);
    for c in s.chars() {
        match c {
            '"' => o.push_str("\\\""),
            '\\' => o.push_str("\\\\"),
            '\n' => o.push_str("\\n"),
            '\r' => o.push_str("\\r"),
            '\t' => o.push_str("\\t"),
            c if (c as u32) < 0x20 => o.push_str(&format!("\\u{:04x}", c as u32)),
            c => o.push(c),
        }
    }
    o
}
