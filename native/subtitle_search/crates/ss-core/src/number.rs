//! Numbers in folded text, whatever they are written in: 30, ３０, 三十, 卅, 1,200, 1.5万, 百分之五十.

use crate::fold::{Stream, tables};
use std::collections::HashMap;
use std::sync::OnceLock;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Number {
    /// Units `from..to` of the stream.
    pub from: usize,
    pub to: usize,
    /// Plain decimal digits, with "%" for a percentage.
    pub value: String,
    /// A lone 一…九 with nothing around it that says it counts something.
    pub weak: bool,
}

struct Signs {
    digit: HashMap<u32, u8>,
    scale: HashMap<u32, u64>,
    counted: Vec<u32>,
    ordinal: u32,
    point: u32,
    clock: Vec<u32>,
    percent: [u32; 3],
}

fn signs() -> &'static Signs {
    static S: OnceLock<Signs> = OnceLock::new();
    S.get_or_init(|| {
        let one = |c: char| tables().one(c);
        let mut digit = HashMap::new();
        for (value, row) in ["零〇", "一壹", "二两贰", "三叁", "四肆", "五伍", "六陆", "七柒", "八捌", "九玖"].iter().enumerate() {
            digit.extend(row.chars().map(|c| (one(c), value as u8)));
        }
        let scale = [("十拾", 10), ("百佰", 100), ("千仟", 1000), ("万萬", 10_000), ("亿億", 100_000_000)]
            .iter().flat_map(|&(row, v)| row.chars().map(move |c| (tables().one(c), v))).collect();
        Signs {
            digit, scale,
            counted: "个個只隻条條次层層级級星点點分秒关關章集人把位号號天年月日周週小岁歲倍块塊元刀血滴波轮輪局场場阶階段张張件套本页頁题題课課颗顆枚发發名种種样樣句遍回代期楼樓队隊排格键鍵抽连連杀殺命费費档檔费"
                .chars().map(one).collect(),
            ordinal: one('第'),
            point: one('点'),
            clock: "分刻钟鐘整半".chars().map(one).collect(),
            percent: [one('百'), one('分'), one('之')],
        }
    })
}

fn chinese_value(digit: &HashMap<u32, u8>, scale: &HashMap<u32, u64>, units: &[u32]) -> Option<u64> {
    if units.iter().all(|u| digit.contains_key(u)) {
        // 二零二六 reads digit by digit.
        return units.iter().try_fold(0u64, |v, u| v.checked_mul(10)?.checked_add(digit[u] as u64));
    }
    let (mut total, mut section, mut now) = (0u64, 0u64, 0u64);
    for u in units {
        if let Some(&d) = digit.get(u) {
            now = d as u64;
        } else {
            let s = *scale.get(u)?;
            if s >= 10_000 {
                section += now;
                if section == 0 {
                    return None; // a bare 万
                }
                total = if s == 100_000_000 { (total + section).checked_mul(s)? } else { total + section.checked_mul(s)? };
                section = 0;
            } else {
                section += if now == 0 { s } else { now * s };
            }
            now = 0;
        }
    }
    // 一百二 is 120, 三千五 is 3500, 一万二 is 12000.
    if now > 0 && units.len() >= 3 {
        if let Some(&s) = scale.get(&units[units.len() - 2]) {
            if s >= 100 {
                now *= s / 10;
            }
        }
    }
    total.checked_add(section)?.checked_add(now)
}

fn trimmed(value: f64) -> String {
    let text = format!("{value:.6}");
    text.trim_end_matches('0').trim_end_matches('.').to_string()
}

/// Every number of `s`, in order, without overlap. `raw` holds the characters `s` was made from.
pub fn numbers(s: &Stream, raw: &[char]) -> Vec<Number> {
    let sign = signs();
    let (units, at) = (&s.units, &s.at);
    let digit_at = |i: usize| i < units.len() && (0x30..=0x39).contains(&units[i]);
    let between = |i: usize| -> Option<char> {
        // The one raw character between unit i-1 and unit i.
        (at[i] == at[i - 1] + 2).then(|| raw.get(at[i] as usize - 1).copied()).flatten()
    };
    let mut out = Vec::new();
    let mut i = 0;
    while i < units.len() {
        let mut percent = units.len() > i + 3 && units[i..i + 3] == sign.percent;
        let from = i;
        let mut j = if percent { i + 3 } else { i };
        let begin = j;
        if digit_at(j) {
            let mut text = String::new();
            let mut dots = 0;
            loop {
                while digit_at(j) && (j == begin || !s.gap[j] || text.ends_with('.') || text.ends_with(',')) {
                    if text.ends_with(',') {
                        text.pop();
                    }
                    text.push(units[j] as u8 as char);
                    j += 1;
                }
                if !digit_at(j) || dots > 0 {
                    break;
                }
                match between(j) {
                    Some('.' | '．') => {
                        text.push('.');
                        dots += 1;
                    }
                    Some(',' | '，') if (0..3).all(|k| digit_at(j + k) && (k == 0 || !s.gap[j + k])) && !(digit_at(j + 3) && !s.gap[j + 3]) => text.push(','),
                    _ => break,
                }
            }
            let mut value: f64 = text.parse().unwrap_or(0.0);
            let mut plain = text.trim_start_matches('0').to_string();
            if plain.is_empty() || plain.starts_with('.') {
                plain.insert(0, '0');
            }
            if plain.contains('.') {
                plain = plain.trim_end_matches('0').trim_end_matches('.').to_string();
            }
            if j < units.len() && !s.gap[j] {
                let next = units[j];
                let slang = match next { 0x6B => Some(1000u64), 0x77 => Some(10_000), _ => None };
                let letter_after = units.get(j + 1).is_some_and(|&u| crate::fold::is_ascii_alnum(u)) && !s.gap.get(j + 1).copied().unwrap_or(true);
                if let Some(&scale) = sign.scale.get(&next).filter(|&&v| v >= 1000).or(slang.as_ref().filter(|_| !letter_after)) {
                    value *= scale as f64;
                    plain = trimmed(value);
                    j += 1;
                }
            }
            if units.get(j) == Some(&('%' as u32)) {
                percent = true;
                j += 1;
            }
            out.push(Number { from, to: j, value: if percent { plain + "%" } else { plain }, weak: false });
            i = j;
            continue;
        }
        while j < units.len() && (sign.digit.contains_key(&units[j]) || sign.scale.contains_key(&units[j])) && (j == begin || !s.gap[j]) {
            j += 1;
        }
        if j == begin {
            i += 1;
            continue;
        }
        let Some(whole) = chinese_value(&sign.digit, &sign.scale, &units[begin..j]) else {
            i = j;
            continue;
        };
        let mut value = whole.to_string();
        let mut weak = false;
        if j < units.len() && units[j] == sign.point && !s.gap[j] {
            let mut k = j + 1;
            while k < units.len() && sign.digit.contains_key(&units[k]) && !s.gap[k] {
                k += 1;
            }
            if k > j + 1 && !units.get(k).is_some_and(|u| sign.clock.contains(u) || sign.scale.contains_key(u)) {
                let tail: String = units[j + 1..k].iter().map(|u| (b'0' + sign.digit[u]) as char).collect();
                value = format!("{whole}.{tail}").trim_end_matches('0').trim_end_matches('.').to_string();
                j = k;
            }
        }
        if j - begin == 1 && !percent {
            let before = begin > 0 && units[begin - 1] == sign.ordinal;
            let after = units.get(j).is_some_and(|u| sign.counted.contains(u));
            let alone = (begin == 0 || s.gap[begin]) && (j == units.len() || s.gap[j]);
            weak = !(before || after || alone);
        }
        out.push(Number { from, to: j, value: if percent { value + "%" } else { value }, weak });
        i = j;
    }
    out
}

pub fn values(text: &str) -> Vec<String> {
    let raw: Vec<char> = text.chars().collect();
    numbers(&Stream::of(text), &raw).into_iter().map(|n| n.value).collect()
}
