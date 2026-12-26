//! Questions in Chinese, read by rules: 剛剛那個技能, 迪莫第一次介紹, A 和 B 相距十秒內, 某人說話後其他人立刻笑.
//!
//! No model and no guessing in the dark: a question becomes the same [`Query`] a host could have written, with a sentence
//! that says how it was read, so a person can see and correct it.

use crate::find::same_length;
use crate::index::{Index, Layer};
use crate::number::values;
use crate::query::{Match, Node, Order, Preset, Query, Scope, Side, TextAsk, Who, Per, RepeatBy};
use crate::terms::Glossary;
use regex::Regex;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::sync::{Mutex, OnceLock};

/// Where the person is while asking.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Moment {
    pub project_id: Option<String>,
    /// The playhead.
    pub at_ms: Option<i64>,
    /// The caption that is selected, for 「跟這句相似」.
    pub key: Option<String>,
    pub scope: Scope,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Understood {
    pub query: Query,
    /// Names of the rules that were used, for hosts that write their own words.
    pub rules: Vec<String>,
    /// How the question was read.
    pub explain: Vec<String>,
    /// False when words were left over that no rule knows; then the answer is a plain search for them.
    pub sure: bool,
}

/// Rules are written in 简体 and compared in the form the index uses, so 繁體 questions meet the same rules.
fn rule(source: &str) -> Regex {
    static KNOWN: OnceLock<Mutex<HashMap<String, Regex>>> = OnceLock::new();
    let mut known = KNOWN.get_or_init(Default::default).lock().unwrap();
    known.entry(source.to_string()).or_insert_with(|| {
        let source: String = source.replace("{T}", TIME).replace("{C}", CLOCK).replace("{N}", COUNT).chars().map(plain).collect();
        Regex::new(&source).unwrap_or_else(|e| panic!("{e}"))
    }).clone()
}

const COUNT: &str = "(?:[0-9]+(?:\\.[0-9]+)?|[零〇一二两三四五六七八九十百]+)";
const TIME: &str = "(?:(?:[0-9]+(?:\\.[0-9]+)?|[零〇一二两三四五六七八九十百半几]+)个?(?:小时|分钟|分半钟?|分|秒钟|秒))+";
const CLOCK: &str = "(?:[0-9]{1,3}:[0-9]{2}(?::[0-9]{2})?)";
const LINKS: &str = "和|跟|与|以及|还有|、|,|，|\\+|&";

fn plain(c: char) -> char {
    match c {
        '\u{FF01}'..='\u{FF5E}' if !matches!(c, '，' | '？' | '！') => char::from_u32(c as u32 - 0xFEE0).unwrap(),
        '\u{3000}' => ' ',
        c if c.is_ascii() => c.to_ascii_lowercase(),
        c => same_length(c),
    }
}

fn duration(text: &str) -> Option<i64> {
    let mut total = 0.0;
    for m in rule("([0-9.]+|[零〇一二两三四五六七八九十百半几]+)个?(小时|分钟|分半钟?|分|秒钟|秒)").captures_iter(text) {
        let half = plain('半');
        let count: f64 = match &m[1] {
            s if s.starts_with(half) => 0.5,
            s if s.starts_with(plain('几')) => 5.0,
            s => values(s.trim_end_matches(half)).first()?.parse::<f64>().ok()? + if s.ends_with(half) { 0.5 } else { 0.0 },
        };
        let unit = &m[2];
        total += if rule("^小时").is_match(unit) { count * 3_600_000.0 }
            else if rule("^分半").is_match(unit) { count * 60_000.0 + 30_000.0 }
            else if rule("^分").is_match(unit) { count * 60_000.0 }
            else { count * 1000.0 };
    }
    (total > 0.0).then_some(total as i64)
}

fn clock(text: &str) -> i64 {
    text.split(':').fold(0, |t, p| t * 60 + p.parse::<i64>().unwrap_or(0)) * 1000
}

fn shown(ms: i64) -> String {
    let s = ms.max(0) / 1000;
    if s >= 3600 { format!("{}:{:02}:{:02}", s / 3600, s / 60 % 60, s % 60) } else { format!("{:02}:{:02}", s / 60, s % 60) }
}

/// A quotation or a name is one letter to the rules, so that 和 in 和平精英 joins nothing.
const HELD: u32 = 0xE000;

struct Reader<'a> {
    glossary: &'a Glossary,
    /// (as the rules see it, as it was written)
    text: Vec<(char, char)>,
    held: Vec<(String, bool)>,
    /// Speakers of the project, longest names first: (id, name as the rules see it, name).
    speakers: Vec<(String, String, String)>,
    moment: &'a Moment,
    project: Option<String>,
    end: Option<i64>,
    rules: Vec<String>,
    explain: Vec<String>,
    sure: bool,
}

struct Part {
    node: Node,
    says: String,
}

impl Reader<'_> {
    fn said(&mut self, rule: &str, explain: impl Into<String>) {
        self.rules.push(rule.into());
        self.explain.push(explain.into());
    }

    fn body(&self) -> String {
        self.text.iter().map(|c| c.0).collect()
    }

    /// The text of a match as it was written.
    fn written(&self, text: &[(char, char)], bytes: std::ops::Range<usize>) -> Vec<(char, char)> {
        let seen: String = text.iter().map(|c| c.0).collect();
        let from = seen[..bytes.start].chars().count();
        text[from..from + seen[bytes].chars().count()].to_vec()
    }

    /// Takes the first match of a rule out of the question and returns its groups.
    fn take(&mut self, source: &str) -> Option<Vec<Option<String>>> {
        let body = self.body();
        let m = rule(source).captures(&body)?;
        let whole = m.get(0).unwrap();
        let from = body[..whole.start()].chars().count();
        self.text.drain(from..from + whole.as_str().chars().count());
        Some(m.iter().map(|g| g.map(|g| g.as_str().to_string())).collect())
    }

    fn hold(&mut self, index: &Index) {
        // 「…」 is meant word for word.
        let quotes = [('「', '」'), ('『', '』'), ('“', '”'), ('"', '"'), ('《', '》'), ('\'', '\'')];
        let mut i = 0;
        while i < self.text.len() {
            if let Some(&(_, close)) = quotes.iter().find(|q| q.0 == self.text[i].1) {
                if let Some(end) = self.text[i + 1..].iter().position(|c| c.1 == close).map(|n| i + 1 + n).filter(|&e| e > i + 1) {
                    let inside: String = self.text[i + 1..end].iter().map(|c| c.1).collect();
                    self.held.push((inside, true));
                    let mark = char::from_u32(HELD + self.held.len() as u32 - 1).unwrap();
                    self.text.splice(i..=end, [(mark, mark)]);
                }
            }
            i += 1;
        }
        let links = rule(LINKS);
        let mut names: Vec<Vec<char>> = self.glossary.terms.iter().flat_map(|t| &t.names).map(|n| n.text.chars().map(plain).collect::<Vec<char>>())
            .filter(|n| n.len() > 1 && links.is_match(&n.iter().collect::<String>())).collect();
        names.sort_by_key(|n| std::cmp::Reverse(n.len()));
        for name in names {
            while let Some(at) = self.text.windows(name.len()).position(|w| w.iter().map(|c| c.0).eq(name.iter().copied())) {
                self.held.push((self.text[at..at + name.len()].iter().map(|c| c.1).collect(), false));
                let mark = char::from_u32(HELD + self.held.len() as u32 - 1).unwrap();
                self.text.splice(at..at + name.len(), [(mark, mark)]);
            }
        }
        let known = |p: &&crate::index::ProjectInfo| self.project.as_ref().is_none_or(|id| *id == p.project_id);
        for s in index.projects().filter(known).flat_map(|p| &p.speakers).filter(|s| !s.name.trim().is_empty()) {
            self.speakers.push((s.id.clone(), s.name.trim().chars().map(plain).collect(), s.name.trim().into()));
        }
        self.speakers.sort_by_key(|s| std::cmp::Reverse(s.1.chars().count()));
        self.speakers.dedup();
    }

    /// The speaker a clause begins with, all their IDs, and what follows the name.
    fn speaker(&self, text: &[(char, char)]) -> Option<(Vec<String>, String, Vec<(char, char)>)> {
        let seen: String = text.iter().map(|c| c.0).collect();
        let (_, name, written) = self.speakers.iter().find(|s| seen.starts_with(&s.1))?;
        let ids = self.speakers.iter().filter(|s| s.1 == *name).map(|s| s.0.clone()).collect();
        Some((ids, written.clone(), text[name.chars().count()..].to_vec()))
    }

    /// What to look for: a quotation, a kind of term, or words.
    fn thing(&mut self, text: &[(char, char)]) -> Option<Part> {
        let mut text = text.to_vec();
        for source in [
            "(?:是|在|出现在)*(?:什么时候|哪里|哪儿|何时|几分几秒|第几分钟)$",
            "^[\\s,，:：]*(?:(?:关于|有关|某一?个|某位|那个|这个|那位|这位|所有的?|全部的?|任何)\\s*)+",
            "(?:这个词|这个关键词|(?:这?[两三几0-9]个)?关键词|是(?:什么|啥|谁)|叫(?:什么|啥)(?:名字)?)+$",
            "的(?:地方|片段|位置|部分|区域|时候|时刻|字幕|句子|台词|画面|镜头|内容|场景|话|那段|那句|段落|那一段|瞬间)+$",
            "(?:那段|那句|那里|那部分|片段|的)$",
            "[\\s,，。?？!！吗呢啊]+$",
            "^[\\s,，:：]+",
        ] {
            let seen: String = text.iter().map(|c| c.0).collect();
            if let Some(m) = rule(source).find(&seen).filter(|m| m.len() < seen.len()) {
                let from = seen[..m.start()].chars().count();
                text.drain(from..from + m.as_str().chars().count());
            }
        }
        let seen: String = text.iter().map(|c| c.0).collect();
        if seen.trim().is_empty() {
            return None;
        }
        const KINDS: [(&str, &str, &str); 5] = [("技能|招式|大招|绝招", "skill", "技能名稱"), ("角色|人物|英雄|代理人|干员", "character", "角色名稱"),
            ("精灵|宠物|宝可梦", "spirit", "精靈名稱"), ("术语|专有名词|名词", "term", "遊戲術語"), ("道具|物品|武器|装备", "item", "道具名稱")];
        for (words, category, says) in KINDS {
            let count = self.glossary.of_category(category).count();
            if count > 0 && rule(&format!("^(?:{words})(?:的?名称?|名字)?$")).is_match(&seen) {
                return Some(Part { node: Node::Category { category: category.into() }, says: format!("{says}（詞庫 {count} 個）") });
            }
        }
        let mut quoted = false;
        let words: String = text.iter().map(|c| match (c.0 as u32).checked_sub(HELD).and_then(|i| self.held.get(i as usize)) {
            Some((inside, literal)) => {
                quoted |= literal;
                inside.clone()
            }
            None => c.1.to_string(),
        }).collect();
        let words = words.trim().to_string();
        // Words outside the quotation mean it was not only a quotation.
        let literal = quoted && text.iter().filter(|c| !c.0.is_whitespace()).count() == 1;
        let how = if literal { Preset::Find } else { Preset::Smart };
        let says = format!("「{words}」");
        Some(Part { node: Node::Text(TextAsk { text: words, how: Match::Preset(how), across_captions: true, ..Default::default() }), says })
    }

    fn sound(&self, seen: &str) -> Option<(Vec<String>, &'static str)> {
        const SOUNDS: [(&str, &str, &str); 6] = [
            ("(?:大|爆|狂|偷|哄堂大|傻)?笑(?:了|起来|出来|出声|声|场|成一片|翻|死|疯|倒|点|得很大声)*|哈哈+|好笑|搞笑", "laugh", "笑聲"),
            ("掌声|鼓掌|拍手", "applause", "掌聲"), ("音乐|配乐|背景乐|bgm", "music", "音樂"), ("咳嗽|咳", "cough", "咳嗽"),
            ("叹气|叹了口气", "sigh", "嘆氣"), ("哭(?:了|声|起来|出来|泣)*", "cry", "哭聲"),
        ];
        SOUNDS.iter().find(|(words, ..)| rule(&format!(
            "^(?:的|有|在|都|也|就|会|一起|立刻|马上|立即|突然|开始|跟着|忍不住|全部|\\s)*(?:{words})(?:的|了)*(?:地方|片段|位置|部分|区域|时候|时刻|画面|瞬间|段落)?$"
        )).is_match(seen)).map(|(_, kind, says)| (vec![kind.to_string()], *says))
    }

    /// One side of a condition: 小明, 小明說「快跑」, 有人說話, 迪莫.
    fn clause(&mut self, text: &[(char, char)]) -> Option<Part> {
        let mut text = text.to_vec();
        let seen: String = text.iter().map(|c| c.0).collect();
        if let Some(m) = rule("^(?:某个人|某人|有人|任何人|任意人|谁|一个人|说话人|其他人|大家)").find(&seen) {
            text = text[m.as_str().chars().count()..].to_vec();
            let rest: String = text.iter().map(|c| c.0).collect();
            if rule("^(?:说|讲|开口|发言)?(?:话|完|完话|了)*$").is_match(&rest) {
                return Some(Part { node: Node::Speech {}, says: "有人說話".into() });
            }
            let said = rule("^(?:说|讲|提|喊|问)(?:到|过|了|完|起)*").find(&rest).map_or(0, |m| m.as_str().chars().count());
            if let Some((kinds, says)) = self.sound(&rest) {
                return Some(Part { node: Node::Sound { kinds, confirmed_only: false, written: true }, says: says.into() });
            }
            return self.thing(&text[said..]);
        }
        if let Some((ids, name, rest)) = self.speaker(&text) {
            let seen: String = rest.iter().map(|c| c.0).collect();
            let m = rule("^(?:有没有|是不是|曾经|在哪里|什么时候|有)?(?:说话|讲话|说|讲|提到|提过|提起|提|聊到|问|喊|叫|开口|发言)(?:话|到|过|了|的|完|出|起)*").find(&seen);
            let said = m.map_or(0, |m| m.as_str().chars().count());
            if m.is_some() || seen.trim().is_empty() {
                let by = |of: Node| Node::By { of: Box::new(of), speakers: ids.clone(), not_speakers: Vec::new() };
                if let Some((kinds, says)) = self.sound(&seen[m.map_or(0, |m| m.end())..]) {
                    return Some(Part { node: by(Node::Sound { kinds, confirmed_only: false, written: true }), says: format!("{name}的{says}") });
                }
                return Some(match self.thing(&rest[said..]) {
                    Some(what) => Part { node: by(what.node), says: format!("{name}說{}", what.says) },
                    None => Part { node: by(Node::Speech {}), says: format!("{name}說話") },
                });
            }
            if let Some((kinds, says)) = self.sound(&seen) {
                let by = Node::By { of: Box::new(Node::Sound { kinds, confirmed_only: false, written: true }), speakers: ids, not_speakers: Vec::new() };
                return Some(Part { node: by, says: format!("{name}的{says}") });
            }
        }
        if let Some((kinds, says)) = self.sound(&seen) {
            return Some(Part { node: Node::Sound { kinds, confirmed_only: false, written: true }, says: says.into() });
        }
        let said = rule("^(?:说|讲|提|聊|谈)(?:到|过|起|及)+了?").find(&seen).map_or(0, |m| m.as_str().chars().count());
        let end = rule("(?:出现|被?(?:提到|说到|讲到|提及))(?:过|了)*$").find(&seen).filter(|m| m.start() > 0).map_or(text.len(), |m| seen[..m.start()].chars().count());
        self.thing(&text[said.min(end)..end])
    }

    /// 開頭十分鐘, 最後五分鐘, 12:30 附近, 3:00 到 5:00.
    fn times(&mut self, scope: &mut Scope) -> Option<(i64, Side, Option<i64>, String)> {
        if let Some(g) = self.take("(?:从|在)?({C})\\s*(?:到|至|-|~|—)\\s*({C})(?:之间|之内|以内|内|里)?的?") {
            let (a, b) = (clock(g[1].as_ref().unwrap()), clock(g[2].as_ref().unwrap()));
            (scope.from_ms, scope.to_ms) = (Some(a.min(b)), Some(a.max(b)));
            self.said("time_range", format!("只看 {} 到 {}", shown(a.min(b)), shown(a.max(b))));
        }
        if let Some(g) = self.take("(?:在|第)?({C}|{T})(?:的)?(?:附近|左右|前后|那里|那边|那段)的?") {
            let at = g[1].as_ref().unwrap();
            if let Some(at) = if at.contains(':') { Some(clock(at)) } else { duration(at) } {
                return Some((at, Side::Both, Some(60_000), format!("{} 前後一分鐘內，由近到遠", shown(at))));
            }
        }
        if let Some(g) = self.take("(?:影片|视频|全片)?的?(?:最后|结尾|末尾|片尾)(?:的)?({T})(?:以内|之内|内|里)?的?") {
            if let (Some(end), Some(length)) = (self.end, duration(g[1].as_ref().unwrap())) {
                scope.from_ms = Some((end - length).max(0));
                self.said("time_end", format!("只看最後 {}（{} 起）", shown(length), shown(end - length)));
            }
        } else if self.take("(?:在|影片|视频)?(?:结尾|片尾|快结束)(?:的时候|的地方|部分|处)?的?").is_some() {
            if let Some(end) = self.end {
                let length = (end / 10).max(300_000);
                scope.from_ms = Some((end - length).max(0));
                self.said("time_end", format!("只看結尾（{} 起）", shown(end - length)));
            }
        }
        if let Some(g) = self.take("(?:影片|视频)?的?(?:开头|开场|片头|一开始|最开始|最前面|前)(?:的)?({T})(?:以内|之内|内|里)?的?") {
            if let Some(length) = duration(g[1].as_ref().unwrap()) {
                scope.to_ms = Some(length);
                self.said("time_start", format!("只看開頭 {}", shown(length)));
            }
        } else if self.take("(?:在|影片|视频)?(?:开头|开场|片头|一开始|最开始)(?:的时候|的地方|部分|处)?的?").is_some() {
            let length = self.end.map_or(300_000, |e| (e / 10).max(300_000));
            scope.to_ms = Some(length);
            self.said("time_start", format!("只看開頭（{} 以前）", shown(length)));
        }
        if let Some(g) = self.take("^(?:从|在)?(?:第)?({C}|{T})(?:之后|以后|开始)(?:的)?") {
            let at = g[1].as_ref().unwrap();
            if let Some(at) = if at.contains(':') { Some(clock(at)) } else { duration(at) } {
                scope.from_ms = Some(at);
                self.said("time_after", format!("只看 {} 以後", shown(at)));
            }
        }
        None
    }

    fn recent(&mut self) -> Option<(i64, Side, Option<i64>, String)> {
        const TALK: &str = "(?:有人)?(?:说过?的?|讲过?的?|提到的?|提过的?|出现的?|聊到的?|用的?|放的?)?(?:那一?个|这一?个|那一?句|那一?段|那位|的)?";
        let at = || self.moment.at_ms.or(self.end);
        if rule("刚刚|刚才|方才|不久前").is_match(&self.body()) {
            let at = at()?;
            self.take(&format!("(?:刚刚|刚才|方才|不久前){TALK}"));
            return Some((at, Side::Before, Some(180_000), format!("{} 之前三分鐘內，最近的先列", shown(at))));
        }
        if rule("^(?:前面|之前|上面|先前|上一次|上次)|最近一次").is_match(&self.body()) {
            let at = at()?;
            self.take(&format!("^(?:前面|之前|上面|先前|上一次|上次){TALK}|最近一次{TALK}"));
            return Some((at, Side::Before, None, format!("{} 之前，最近的先列", shown(at))));
        }
        if rule("^(?:后面|接下来|之后|下一次|下次|待会)").is_match(&self.body()) {
            let at = at()?;
            self.take(&format!("^(?:后面|接下来|之后|下一次|下次|待会){TALK}"));
            return Some((at, Side::After, None, format!("{} 之後，最近的先列", shown(at))));
        }
        None
    }

    fn structure(&mut self) -> Option<Part> {
        let text = self.text.clone();
        let body = self.body();
        let part = |r: &Reader, m: Option<regex::Match>| m.map_or(Vec::new(), |m| r.written(&text, m.range()));
        let held = body.chars().any(|c| (HELD..HELD + 256).contains(&(c as u32)));
        // Sentences said more than once.
        if !held && rule("(?:重复|反复|相同|同样|一样|一模一样)(?:出现|说过?|讲过?)?(?:过)?(?:的)?(?:句子|话|字幕|台词|内容|句)|(?:句子|话|字幕|台词).*(?:重复|出现了?(?:多次|很多次|不止一次|好几次)|说了(?:好几|很多|多|不止一)[次遍])").is_match(&body) {
            let by = if rule("同音|发音|读音|听起来").is_match(&body) { RepeatBy::Sound } else { RepeatBy::Text };
            self.rules.push("repeats".into());
            let says = if by == RepeatBy::Sound { "發音相同的句子（四個字以上），出現最多次的先列" } else { "重複出現的句子（四個字以上），出現最多次的先列" };
            return Some(Part { node: Node::Repeats { by, min_length: 4, min_count: 2 }, says: says.into() });
        }
        // Sentences like another one.
        if let Some(m) = rule("^(?:跟|和|与|像)?(这句|这一句|这条|当前|选中的?|现在这句)?(?:字幕|句|话|的)*(.*?)(?:很|最|意思)?(?:相似|类似|很像|差不多|相近)(?:的)?(?:句子|字幕|话|台词|内容|地方)*$").captures(&body) {
            if m.get(1).is_some() && self.moment.key.is_some() && self.project.is_some() {
                self.rules.push("similar".into());
                let node = Node::Similar { text: None, project_id: self.project.clone(), key: self.moment.key.clone(), min_score: 0.45 };
                return Some(Part { node, says: "和選取的字幕相似的句子，最像的先列".into() });
            }
            if let Some(Part { node: Node::Text(ask), says }) = self.thing(&part(self, m.get(2))) {
                self.rules.push("similar".into());
                return Some(Part { node: Node::Similar { text: Some(ask.text), project_id: None, key: None, min_score: 0.45 }, says: format!("和{says}相似的句子，最像的先列") });
            }
        }
        // One thing after another.
        let others = "其他人|其它人|别人|旁人|另外的人|另一个人|另外一个人|队友|对方|有人|大家|所有人|全场|全队|观众|弹幕";
        let source = format!("^(.*?[^最])(?:完?(?:之后|以后|后)|完)[\\s,，]*(?:({{T}})(?:以内|之内|内|里))?((?:马上|立刻|立即|随即|紧接着|接着|就|然后|都|也)*)({others})?((?:马上|立刻|立即|随即|紧接着|接着|就|然后|都|也|又|一起|跟着|突然|开始|忍不住)*)(.+)$");
        if let Some(m) = rule(&source).captures(&body) {
            let rest = part(self, m.get(6));
            let seen: String = rest.iter().map(|c| c.0).collect();
            let next = match self.sound(&seen) {
                Some((kinds, says)) => Some(Part { node: Node::Sound { kinds, confirmed_only: false, written: true }, says: says.into() }),
                None => self.clause(&rest),
            };
            let first = self.clause(&part(self, m.get(1)));
            if let (Some(first), Some(next)) = (first, next) {
                let at_once = rule("马上|立刻|立即|随即|紧接着").is_match(&format!("{}{}", &m[3], &m[5]));
                let within = m.get(2).and_then(|t| duration(t.as_str())).unwrap_or(if at_once { 3000 } else { 10_000 });
                let apart = m.get(4).is_some_and(|w| !rule("有人|所有人|大家|全场").is_match(w.as_str()));
                let who = if apart { Who::Different } else { Who::Any };
                self.rules.push("then".into());
                let says = format!("{}，之後 {} 秒內{}{}", first.says, within as f64 / 1000.0, if apart { "另一個人的" } else { "出現" }, next.says);
                return Some(Part { node: Node::Then { first: Box::new(first.node), next: Box::new(next.node), within_ms: within, speaker: who }, says });
            }
        }
        // Things close to each other.
        let near = rule("(?:在|彼此|时间|的|这?[两三几]个(?:词|关键词|字))*(?:相距|相隔|间隔|距离|隔|差)?(?:在|不到|不超过|小于|少于)?({T})(?:以内|之内|内|里面|里)");
        let together = rule("^(?:有)?(?:同时|一起|都)(?:出现|提到|说到|讲到|有)|(?:同时|一起)(?:出现|提到|被提到)");
        let within = near.captures(&body).and_then(|m| Some((m.get(0).unwrap().range(), duration(m.get(1).unwrap().as_str())?)));
        if within.is_some() || together.is_match(&body) {
            let (cut, within) = within.unwrap_or_else(|| (together.find(&body).unwrap().range(), 10_000));
            let mut rest = part(self, rule("(?s)^.*$").find(&body));
            let from = body[..cut.start].chars().count();
            rest.drain(from..from + body[cut].chars().count());
            let seen: String = rest.iter().map(|c| c.0).collect();
            let seen_clean = rule("(?:先后|同时|一起|都|共同)*(?:出现|提到|说到|讲到|被提到|被说到)(?:过|了)*(?:的(?:地方|片段|位置|区域|部分|时候|段落))?").replace(&seen, "|");
            let mut parts = Vec::new();
            for piece in rule(&format!("{LINKS}|\\|")).split(&seen_clean) {
                // Back to the words as written: the pieces are in order.
                let Some(at) = seen.find(piece).filter(|_| !piece.trim().is_empty()) else { continue };
                let from = seen[..at].chars().count();
                if let Some(p) = self.clause(&rest[from..from + piece.chars().count()]) {
                    parts.push(p);
                }
            }
            if parts.len() > 1 {
                self.rules.push("close".into());
                let says = format!("{}相距 {} 秒以內", parts.iter().map(|p| p.says.as_str()).collect::<Vec<_>>().join("和"), within as f64 / 1000.0);
                return Some(Part { node: Node::All { of: parts.into_iter().map(|p| p.node).collect(), within_ms: Some(within), speaker: Who::Any }, says });
            }
        }
        // The first, the last, the n-th time.
        if let Some(m) = rule("(第一次|首次|头一次|初次|最早|最先|第一个)|(最后一次|最后一个)|第({N})次").captures(&body) {
            let nth = if m.get(1).is_some() { 1 } else if m.get(2).is_some() { -1 } else { m.get(3).and_then(|n| values(n.as_str()).first()?.parse().ok()).unwrap_or(1) };
            let mut rest = part(self, rule("(?s)^.*$").find(&body));
            let whole = m.get(0).unwrap();
            let from = body[..whole.start()].chars().count();
            rest.drain(from..from + whole.as_str().chars().count());
            let seen: String = rest.iter().map(|c| c.0).collect();
            let introduced = rule("(?:被)?(?:介绍|登场|出场|亮相|初登场)").is_match(&seen);
            let verbs = rule("(?:在|是)?(?:被|有人)?(?:介绍|登场|出场|亮相|出现|提到|提及|提起|说到|说起|讲到|说出|说|讲|遇到|遇见|使用|用出|用|放出|放|打|见到|看到)(?:到|了|过)*").find(&seen);
            let mut words = rest.clone();
            if let Some(v) = verbs {
                let from = seen[..v.start()].chars().count();
                words.drain(from..from + v.as_str().chars().count());
            }
            let speaker = self.speaker(&rest).filter(|_| verbs.is_some_and(|v| v.start() > 0));
            let what = match &speaker {
                // 小明第一次說「快跑」 is about who says it; 迪莫第一次出現 is about the name.
                Some((ids, name, after)) if rule("^(?:说|讲|提|喊|问|笑)").is_match(&after.iter().map(|c| c.0).collect::<String>()) => {
                    let after = after.clone();
                    let of = self.clause(&[&"有人".chars().map(|c| (plain(c), c)).collect::<Vec<_>>()[..], &after[..]].concat());
                    of.map(|p| Part { node: Node::By { of: Box::new(p.node), speakers: ids.clone(), not_speakers: vec![] }, says: format!("{name}說{}", p.says) })
                }
                _ => self.thing(&words),
            };
            if let Some(what) = what {
                if introduced && nth == 1 {
                    self.rules.push("introduction".into());
                    return Some(Part { node: Node::Introduction { of: Box::new(what.node) }, says: format!("第一次提到{}，以及最像在介紹的那一句", what.says) });
                }
                self.rules.push("pick".into());
                let says = match nth { 1 => format!("第一次出現的{}", what.says), -1 => format!("最後一次出現的{}", what.says), n => format!("第 {n} 次出現的{}", what.says) };
                return Some(Part { node: Node::Pick { of: Box::new(what.node), nth, per: Per::Project }, says });
            }
        }
        // 介紹 without "first".
        if let Some(m) = rule("^(?:哪里)?(?:介绍)(?:了|过|一下)?(.+)$|^(.+?)(?:是)?(?:在哪里|什么时候|哪里)?(?:的)?(?:介绍|登场|初登场|亮相)(?:的(?:地方|片段|时候))?$").captures(&body) {
            let words = part(self, m.get(1).or(m.get(2)));
            if let Some(what) = self.thing(&words) {
                self.rules.push("introduction".into());
                return Some(Part { node: Node::Introduction { of: Box::new(what.node) }, says: format!("第一次提到{}，以及最像在介紹的那一句", what.says) });
            }
        }
        if let Some(m) = rule("^除了(.+?)(?:以外|之外)?(?:的人|其他人|的其他人|,|，)*(?:还有)?(?:谁|有人|都)*(?:说|讲|提)(?:到|过|了|的)*(.*)$").captures(&body) {
            if let Some((ids, name, _)) = self.speaker(&part(self, m.get(1))) {
                let what = self.thing(&part(self, m.get(2))).unwrap_or(Part { node: Node::Speech {}, says: "說話".into() });
                self.rules.push("by".into());
                return Some(Part { node: Node::By { of: Box::new(what.node), speakers: Vec::new(), not_speakers: ids }, says: format!("{name}以外的人說{}", what.says) });
            }
        }
        // Who said it, where, when: the words are what is asked for.
        let ask = "(?:哪里|哪儿|在哪里?|什么时候|何时|几分几秒|哪一?段|哪一?句|哪些(?:地方|人)|谁|有没有人?|是否有人|是不是有人)";
        if let Some(m) = rule(&format!("^(?:在|是)?{ask}(?:有|曾|曾经|会|在)?(?:人)?(?:说|讲|提|出现|喊|问|聊)(?:到|过|了|起|及)*(.+)$|^(.+?)(?:是|都)?(?:在)?{ask}(?:有|被|会)?(?:说|讲|提|出现|登场|聊)?(?:到|过|了|起|及|的)*$")).captures(&body) {
            let words = part(self, m.get(1).or(m.get(2)));
            if let Some(what) = self.clause(&words) {
                self.rules.push("mention".into());
                return Some(what);
            }
        }
        None
    }

    fn words(&mut self) -> Option<Part> {
        let text = self.text.clone();
        let body = self.body();
        if rule("怎么|为什么|如何|多少|吗$|呢$").is_match(&body) {
            self.sure = false;
        }
        let spoken = self.speaker(&text).is_some_and(|(_, _, rest)| rule("^(?:有没有|曾经)?(?:说|讲|提|聊|问|喊|叫|笑|哭)").is_match(&rest.iter().map(|c| c.0).collect::<String>()));
        if spoken || rule("^(?:有人|某人|大家|其他人|谁)").is_match(&body) || self.sound(&body).is_some() || rule("^(?:说|讲|提|聊|谈)(?:到|过|起|及)").is_match(&body) {
            self.rules.push("said".into());
            return self.clause(&text);
        }
        // Several words: close together, in any order. Letters alone may be one phrase or pinyin.
        let mut pieces: Vec<&[(char, char)]> = text.split(|c| c.0.is_whitespace()).filter(|p| !p.is_empty()).collect();
        if pieces.len() == 1 {
            let links = rule(LINKS);
            let whole: String = pieces[0].iter().map(|c| c.0).collect();
            if links.is_match(&whole) && self.glossary.named(&whole).next().is_none() {
                pieces = pieces[0].split(|c| links.is_match(&c.0.to_string())).filter(|p| !p.is_empty()).collect();
            }
        } else if pieces.iter().all(|p| p.iter().all(|c| c.0.is_ascii())) {
            return self.thing(&text);
        }
        if pieces.len() < 2 || pieces.len() > 8 {
            return self.thing(&text);
        }
        let parts: Vec<Part> = pieces.into_iter().map(<[_]>::to_vec).collect::<Vec<_>>().iter().filter_map(|p| self.thing(p)).collect();
        self.rules.push("close".into());
        let says = format!("{}相距 10 秒以內", parts.iter().map(|p| p.says.as_str()).collect::<Vec<_>>().join("和"));
        Some(Part { node: Node::All { of: parts.into_iter().map(|p| p.node).collect(), within_ms: Some(10_000), speaker: Who::Any }, says })
    }
}

pub fn understand(question: &str, moment: &Moment, index: &Index, glossary: &Glossary) -> Understood {
    let only = |list: &Option<Vec<String>>| list.as_ref().filter(|l| l.len() == 1).map(|l| l[0].clone());
    let project = moment.project_id.clone().or(only(&moment.scope.projects)).or_else(|| {
        let mut all = index.projects();
        all.next().filter(|_| all.next().is_none()).map(|p| p.project_id.clone())
    });
    let end = project.as_ref().and_then(|p| index.project_number(p)).map(|p| {
        index.order[index.project_range(p)].iter().map(|&d| index.meta[d as usize].end).max().unwrap_or(0)
    });
    let mut r = Reader {
        glossary, text: question.trim().chars().map(|c| (plain(c), c)).collect(), held: Vec::new(), speakers: Vec::new(), moment, project, end,
        rules: Vec::new(), explain: Vec::new(), sure: true,
    };
    r.hold(index);
    r.take("[\\s?？。!！~～]+$");
    let asked = r.text.clone();
    r.take("^(?:请|帮我|给我|麻烦|我想要?|我要|想要?|能不能|可以|\\s)*(?:(?:找出|找到|找一下|找找|找|搜索|搜寻|搜一下|搜|查找|查询|查一下|查|定位到?|跳到|跳转到|回到|看看|显示|列出|标出)(?:所有的?|全部的?|一下)?)?");
    let mut scope = moment.scope.clone();
    let translated = r.take("(?:在)?(?:译文|翻译|翻译字幕)(?:里面?|中)?的?").is_some();
    let near = r.times(&mut scope).or_else(|| r.recent());
    if near.is_some() && scope.projects.is_none() {
        scope.projects = r.project.clone().map(|p| vec![p]);
    }
    let structured = r.structure();
    let plain_words = structured.is_none();
    let found = structured.or_else(|| r.words()).or_else(|| {
        // Nothing but words of the rules: then they are what is asked for.
        r.text = asked;
        r.thing(&r.text.clone())
    });
    let mut part = found.unwrap_or(Part { node: Node::Text(TextAsk { text: question.trim().into(), across_captions: true, ..Default::default() }), says: format!("「{}」", question.trim()) });
    if !plain_words || !r.rules.is_empty() || near.is_some() {
        r.explain.insert(0, format!("找{}", part.says));
    } else {
        r.explain.insert(0, format!("找關鍵詞{}", part.says));
        r.rules.push("words".into());
    }
    if let (Some((at_ms, side, within_ms, says)), Some(project_id)) = (near.clone(), r.project.clone()) {
        part.node = Node::Near { of: Box::new(part.node), project_id, at_ms, side, within_ms };
        r.said("near", says);
    }
    let mut query = Query::new(part.node);
    if scope.layers.is_none() && (translated || near.is_some() || !plain_words) {
        // People ask about what was said. A translation of the same caption is not a second answer.
        scope.layers = Some(vec![if translated { Layer::Translation } else { Layer::Original }]);
    }
    query.scope = scope;
    query.order = if plain_words { Order::Relevance } else { Order::Time };
    Understood { query, rules: r.rules, explain: r.explain, sure: r.sure }
}
