use ss_core::fold::byte_range;
use ss_core::query::{Caption, Level, State};
use ss_core::replace::{Plan, Reason};
use ss_core::{Answer, Index};
use std::io::IsTerminal;

pub fn level(level: Level) -> &'static str {
    match level {
        Level::Exact => "完全相同",
        Level::Case => "大小寫不同",
        Level::Pattern => "正規表示式",
        Level::Fold => "繁簡或寫法不同",
        Level::Number => "同一個數字",
        Level::Alias => "別名",
        Level::KnownError => "已知錯字",
        Level::Pinyin => "拼音",
        Level::Homophone => "同音",
        Level::Initials => "拼音首字母",
        Level::NearSound => "近音",
        Level::Asr => "可能聽錯",
        Level::Fuzzy => "差幾個字",
        Level::Similar => "相似句",
        Level::Meaning => "意思相近",
        Level::Event => "條件符合",
    }
}

fn time(ms: i64) -> String {
    format!("{:02}:{:02}:{:02}.{:03}", ms / 3_600_000, ms / 60_000 % 60, ms / 1000 % 60, ms % 1000)
}

/// The caption with what was found marked.
fn marked(c: &Caption, color: bool) -> String {
    let (a, b) = if color { ("\x1b[1;33m", "\x1b[0m") } else { ("【", "】") };
    let mut spans: Vec<[u32; 2]> = c.spans.iter().map(|s| s.chars).collect();
    spans.sort_unstable();
    let (mut out, mut done) = (String::new(), 0);
    for [from, to] in spans {
        let (x, y) = byte_range(&c.text, from, to);
        // Two parts of a query may have found the same words.
        if x >= done {
            out += &c.text[done..x];
            out += a;
            out += &c.text[x..y];
            out += b;
            done = y;
        }
    }
    (out + &c.text[done..]).replace('\n', " / ")
}

pub fn answer(answer: &Answer, index: &Index) {
    let color = std::io::stdout().is_terminal();
    let many = index.projects().count() > 1;
    let mut group = None;
    for r in &answer.results {
        if r.group.is_some() && r.group != group {
            println!("── 第 {} 組", r.group.unwrap() + 1);
            group = r.group;
        }
        let info = index.project(&r.project_id);
        for (i, c) in r.captions.iter().enumerate() {
            let who = info.and_then(|p| p.speakers.iter().find(|s| s.id == c.speaker_id)).map_or(c.speaker_id.as_str(), |s| &s.name);
            let project = if many && i == 0 { format!("{}  ", info.map_or("", |p| &p.name)) } else { String::new() };
            let mut levels: Vec<&str> = c.spans.iter().map(|s| level(s.level)).collect();
            levels.dedup();
            let via = c.spans.iter().find_map(|s| s.via.as_ref()).filter(|v| v.term != v.name).map_or(String::new(), |v| format!("（{}＝{}）", v.name, v.term));
            println!("{}{project}{}  {}{}  {}  [{}]{via}", if i > 0 { "  ↳ " } else { "" }, time(c.start_ms), if who.is_empty() { String::new() } else { format!("{who}：") },
                marked(c, color), c.key, levels.join("、"));
        }
        for s in &r.sounds {
            println!("  ♪ {}–{}  {}{}{}", time(s.start_ms), time(s.end_ms), s.kind, if s.confirmed { "" } else { "（未確認）" }, if s.speaker_id.is_none() { "（不知道是誰）" } else { "" });
        }
    }
    let levels: Vec<String> = answer.levels.iter().map(|(l, n)| format!("{} {n}", level(*l))).collect();
    println!("\n共 {} 個結果、{} 處{}，{:.2} 毫秒", answer.total, answer.places, if levels.is_empty() { String::new() } else { format!("（{}）", levels.join("、")) }, answer.elapsed_us as f64 / 1000.0);
    for p in answer.projects.iter().filter(|p| matches!(p.state, State::Stale | State::Missing)) {
        println!("注意：{} 的索引不是最新的（{:?}）", p.project_id, p.state);
    }
}

pub fn plan(plan: &Plan, limit: usize) {
    println!("會被改的原文（一種寫法一行）：");
    for s in &plan.surfaces {
        println!("  {} 「{}」→「{}」  {} 處、{} 條  [{}]{}", if s.selected { "✔" } else { "　" }, s.text, s.to, s.places, s.captions, level(s.level),
            if s.blocked { "（這個改法被人禁止過）" } else { "" });
    }
    println!("所在字幕：");
    for r in plan.rows.iter().take(limit) {
        let words: Vec<&str> = r.edits.iter().map(|e| plan.surfaces[e.surface].text.as_str()).collect();
        println!("  {}  {}  {}  〔{}〕", time(r.start_ms), r.key, r.before.replace('\n', " / "), words.join("、"));
    }
    if plan.rows.len() > limit {
        println!("  …還有 {} 條（-n 可以看更多）", plan.rows.len() - limit);
    }
    let why = |r: Reason| match r {
        Reason::Locked => "已鎖定", Reason::SpeakerLocked => "軌道已鎖定", Reason::Confirmed => "人工確認過", Reason::Manual => "人工改過", Reason::Special => "特殊資料",
        Reason::InsideMarkup => "在標籤或公式裡", Reason::AcrossCaptions => "跨兩條字幕", Reason::WouldBeEmpty => "會變成空白", Reason::Changed => "文字已變", Reason::Missing => "已不存在",
    };
    for (reason, count) in &plan.skipped_by_reason {
        let keys: Vec<&str> = plan.skipped.iter().filter(|s| s.reason == *reason).take(6).map(|s| s.key.as_str()).collect();
        println!("不會動（{}）：{count} 處  {}{}", why(*reason), keys.join("、"), if *count > keys.len() { "…" } else { "" });
    }
}
