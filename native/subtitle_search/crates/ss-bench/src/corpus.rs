//! Captions of a long game stream, the same ones on every run.
//!
//! Sentences come from templates filled with everyday words (common ones often, rare ones seldom), names from the
//! repository's game profiles, numbers in several spellings, some English, laughter, 繁體 lines and misheard names.

use ss_core::terms::TermRow;
use ss_core::{ProjectInfo, Row, SoundEvent, Speaker};
use std::path::Path;

pub struct Dice(pub u64);

impl Dice {
    pub fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }

    pub fn below(&mut self, n: usize) -> usize {
        (self.next() % n as u64) as usize
    }

    fn part(&mut self) -> f64 {
        (self.next() >> 11) as f64 / (1u64 << 53) as f64
    }

    pub fn pick<'a, T>(&mut self, list: &'a [T]) -> &'a T {
        &list[self.below(list.len())]
    }

    /// Early entries far more often than late ones.
    fn often<'a, T>(&mut self, list: &'a [T]) -> &'a T {
        let n = list.len() as f64;
        &list[((n + 1.0).powf(self.part()) - 1.0) as usize % list.len()]
    }
}

const TEMPLATES: [&str; 40] = [
    "我们先去{w}一下", "这个{w}真的很{w}", "{n}现在{d}级了", "用{n}打他的{w}", "你有没有{w}过{n}", "我觉得{w}比{w}好一点", "等一下，{n}要来了", "{w}{w}", "刚才那个{n}怎么{w}的",
    "还有{d}秒", "血量只剩{d}%", "这波{w}可以", "不是，我说的是{n}", "大家{w}一下弹幕", "{e}", "他的{n}好了没有", "我先{w}，你去{w}", "{n}和{n}一起上", "为什么{w}不能{w}啊",
    "这里有一个{w}", "别{w}，小心{n}", "谢谢{w}的礼物", "第{d}次了", "花了{d}块钱", "{w}的时候一定要{w}", "我就知道会{w}", "没事没事，慢慢{w}", "{n}这个技能{w}吗", "完了完了，{w}了",
    "那边的{w}是不是{n}", "今天的{w}就到这里", "他说{w}，结果{w}", "{e}，{w}", "对，就是{w}", "我{w}了{d}个{w}", "这关的{n}有点{w}", "要不要换{n}", "好像是{w}吧", "你们{w}到了吗", "先把{n}{w}掉",
];
const LAUGHS: [&str; 6] = ["哈哈哈哈", "笑死我了", "哈哈哈", "呵呵", "hhhh", "哈哈哈哈哈哈"];
const ENGLISH: [&str; 14] = ["nice", "boss", "critical hit", "OK OK", "let's go", "GG", "what", "oh my god", "level up", "BOSS", "combo", "no way", "one more time", "easy"];
const DIGITS: [&str; 16] = ["15", "十五", "3", "三", "100", "一百", "两", "2", "50", "五十", "20", "二十", "1.5", "7", "99", "三十二"];
/// Enough of 繁體 for lines that look as an importer leaves them.
const TRADITIONAL: [(char, char); 24] = [('们', '們'), ('这', '這'), ('个', '個'), ('说', '說'), ('来', '來'), ('时', '時'), ('现', '現'), ('级', '級'), ('过', '過'), ('还', '還'), ('没', '沒'),
    ('为', '為'), ('么', '麼'), ('点', '點'), ('边', '邊'), ('对', '對'), ('会', '會'), ('换', '換'), ('钱', '錢'), ('块', '塊'), ('谢', '謝'), ('样', '樣'), ('机', '機'), ('发', '發')];

pub struct Corpus {
    pub info: ProjectInfo,
    pub rows: Vec<Row>,
    pub names: Vec<String>,
}

/// Terms of game_profiles.json alone; its word lists under lexicons/ have licences of their own and are not needed here.
pub fn terms(root: &Path) -> Result<ss_core::GlossaryRows, String> {
    ss_files::read_glossary(&root.join("game_profiles.json"), &[])
}

pub fn corpus(root: &Path, count: usize) -> Result<Corpus, String> {
    let mut d = Dice(2026);
    let terms: Vec<TermRow> = terms(root)?.terms;
    let mut names: Vec<(String, Vec<String>)> = terms.into_iter()
        .map(|t| (t.canonical, t.aliases.into_iter().map(|a| match a { ss_core::terms::AliasRow::Plain(a) => a, ss_core::terms::AliasRow::Kind { text, .. } => text }).collect())).collect();
    names.sort();
    names.dedup_by(|a, b| a.0 == b.0);
    let mut words: Vec<String> = include_str!("../../ss-core/data/everyday.txt").lines().filter(|l| !l.is_empty() && !l.starts_with('#')).map(String::from).collect();
    for list in [names.len(), words.len()].into_iter().enumerate() {
        for i in (1..list.1).rev() {
            let j = d.below(i + 1);
            if list.0 == 0 { names.swap(i, j) } else { words.swap(i, j) }
        }
    }
    let speakers: Vec<Speaker> = (1..=6).map(|i| Speaker { id: format!("S{i:02}"), name: format!("主播{i}") }).collect();
    let (mut rows, mut events, mut at) = (Vec::with_capacity(count), Vec::new(), 1000i64);
    for i in 0..count {
        let laugh = d.below(40) == 0;
        let mut text = String::new();
        if laugh {
            text += d.pick(&LAUGHS);
        } else {
            let mut rest = *d.pick(&TEMPLATES);
            while let Some(open) = rest.find('{') {
                text += &rest[..open];
                match &rest[open + 1..open + 2] {
                    "w" => text += d.often(&words),
                    "d" => text += d.pick(&DIGITS),
                    "e" => text += d.pick(&ENGLISH),
                    _ => {
                        let (name, heard) = d.often(&names).clone();
                        text += if !heard.is_empty() && d.below(5) == 0 { d.pick(&heard) } else { &name };
                    }
                }
                rest = &rest[open + 3..];
            }
            text += rest;
            if d.below(12) == 0 {
                text = text.chars().map(|c| TRADITIONAL.iter().find(|t| t.0 == c).map_or(c, |t| t.1)).collect();
            }
        }
        let length = 700 + 160 * text.chars().count() as i64;
        if laugh && d.below(2) == 0 {
            events.push(SoundEvent { id: format!("e{i}"), kind: "laugh".into(), start_ms: at - 300, end_ms: at + length, confirmed: d.below(2) == 0, speaker_id: None });
        }
        rows.push(Row {
            cue_id: format!("{:08x}", (i as u32).wrapping_mul(0x9E37_79B1)), text, start_ms: at, end_ms: at + length, speaker_id: d.often(&speakers).id.clone(),
            language: "zh".into(), source: "asr".into(), ..Default::default()
        });
        at += length + d.below(1500) as i64;
    }
    let info = ProjectInfo { project_id: "bench".into(), epoch: "run".into(), revision: 1, speakers, events, ..Default::default() };
    Ok(Corpus { info, rows, names: names.into_iter().map(|n| n.0).collect() })
}

/// Needles by kind, the same for every backend. All of them are typed as they stand in some caption, except `none`.
pub fn needles(corpus: &Corpus) -> Vec<(&'static str, Vec<String>)> {
    let mut d = Dice(7);
    let n = corpus.rows.len();
    let mut piece = |length: usize| -> String {
        loop {
            let chars: Vec<char> = corpus.rows[d.below(n)].text.chars().collect();
            if chars.len() >= length {
                let from = d.below(chars.len() - length + 1);
                let piece = &chars[from..from + length];
                if piece.iter().all(|c| ('\u{4e00}'..'\u{9fff}').contains(c)) {
                    return piece.iter().collect();
                }
            }
        }
    };
    let mut many = |length: usize, count: usize| (0..count).map(|_| piece(length)).collect::<Vec<_>>();
    vec![
        ("one", ["的", "我", "技", "迪", "魔", "雷"].map(String::from).to_vec()),
        ("two", many(2, 100)),
        ("four", many(4, 100)),
        ("names", corpus.names.iter().filter(|n| n.chars().count() >= 2 && n.chars().all(|c| c > '\u{4e00}')).take(100).cloned().collect()),
        ("english", ["boss", "critical", "combo", "easy", "level up", "GG"].map(String::from).to_vec()),
        ("common", ["我们", "这个", "一下", "哈哈", "完了", "小心"].map(String::from).to_vec()),
        ("none", ["量子纠缠", "北京烤鸭", "zzxxyy", "龘靐齉", "暗物质引擎", "莫比乌斯环"].map(String::from).to_vec()),
    ]
}
