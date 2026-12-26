//! subsearch: find things in subtitles.
//!
//! Every command takes subtitle files, saved projects and folders, or an index file made by `subsearch index`. Files are
//! only read; `replace` writes a new file and never an existing one.

mod service;
mod show;

use clap::{Args, Parser, Subcommand, ValueEnum};
use ss_core::nl::Moment;
use ss_core::query::{Match, Order, Preset, Scope, Status, TextAsk};
use ss_core::replace::{Confirm, Current, ReplaceAsk, finish};
use ss_core::{Applied, Engine, Glossary, GlossaryRows, Index, Layer, Node, Query, run_scan};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::Instant;

#[derive(Parser)]
#[command(name = "subsearch", version, about = "字幕搜尋：關鍵詞、繁簡、拼音、同音字、ASR 錯字、時間與事件條件")]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// 建立或更新索引檔；沒有變動的檔案和字幕不會重做
    Index {
        #[arg(required = true)]
        sources: Vec<PathBuf>,
        #[arg(short, long, default_value = "subtitles.ssidx")]
        out: PathBuf,
    },
    /// 搜尋文字
    Search {
        text: String,
        #[arg(required = true)]
        sources: Vec<PathBuf>,
        #[command(flatten)]
        how: How,
        #[command(flatten)]
        common: Common,
    },
    /// 用一句話問：「剛剛那個技能」「迪莫第一次介紹」「某人說話後其他人立刻笑」
    Ask {
        question: String,
        #[arg(required = true)]
        sources: Vec<PathBuf>,
        /// 播放位置，例如 12:30
        #[arg(long)]
        at: Option<String>,
        /// 目前選取的字幕
        #[arg(long)]
        key: Option<String>,
        #[command(flatten)]
        common: Common,
    },
    /// 執行 JSON 查詢（檔案，或 - 代表標準輸入）
    Query {
        #[arg(value_name = "JSON")]
        file: PathBuf,
        #[arg(required = true)]
        sources: Vec<PathBuf>,
        #[command(flatten)]
        common: Common,
    },
    /// 列出真正會被改的原文；加上 --confirm 和 --out 才產生新檔案
    Replace {
        text: String,
        #[arg(value_name = "TO")]
        replacement: String,
        #[arg(required = true)]
        source: PathBuf,
        #[command(flatten)]
        how: How,
        #[command(flatten)]
        common: Common,
        /// 確認要改的原文，照列出的樣子一個一個給
        #[arg(long)]
        confirm: Vec<String>,
        /// 寫到這個新檔案（.srt 或 .jsonl）；已存在的檔案不會被覆蓋
        #[arg(long)]
        out: Option<PathBuf>,
    },
    /// JSON 行服務：標準輸入一行一個要求，標準輸出一行一個回答
    Serve {
        /// 開始時載入的索引檔（可以不存在）
        #[arg(long)]
        index: Option<PathBuf>,
        #[arg(long)]
        glossary: Vec<PathBuf>,
    },
    /// 把檔案讀成引擎的資料列（一行一個 JSON），看看引擎看到了什麼
    Rows { source: PathBuf },
    /// 索引的大小與狀態
    Stats { sources: Vec<PathBuf> },
    /// 拿索引和逐條掃描對答案，確認索引沒有壞
    Check { sources: Vec<PathBuf> },
}

#[derive(Clone, Copy, ValueEnum)]
enum Mode {
    /// 一模一樣的字
    Exact,
    /// 現在 Studio 查找的行為：不分大小寫
    Studio,
    /// 再加繁簡、全半形、空白標點、數字寫法
    Find,
    /// 再加別名、拼音、同音、ASR 錯字；找不到才給模糊結果
    Smart,
    /// 所有層次
    All,
    /// 正規表示式
    Regex,
}

#[derive(Args)]
struct How {
    #[arg(short, long, value_enum, default_value = "smart")]
    mode: Mode,
    #[arg(long)]
    case_sensitive: bool,
    #[arg(long)]
    whole_word: bool,
}

impl How {
    fn node(&self, text: &str) -> Node {
        let how = match self.mode {
            Mode::Regex => return Node::Regex { pattern: text.into(), case_sensitive: self.case_sensitive, any_script: false },
            Mode::Exact => Preset::Exact,
            Mode::Studio => Preset::Studio,
            Mode::Find => Preset::Find,
            Mode::Smart => Preset::Smart,
            Mode::All => Preset::All,
        };
        Node::Text(TextAsk {
            text: text.into(), how: Match::Preset(how), case_sensitive: self.case_sensitive, whole_word: self.whole_word, across_captions: true, max_errors: None,
        })
    }
}

#[derive(Args)]
struct Common {
    /// 詞庫：game_profiles.json、lexicons 資料夾，或兩者所在的資料夾
    #[arg(short, long)]
    glossary: Vec<PathBuf>,
    /// 只用這些遊戲的詞
    #[arg(long)]
    game: Vec<String>,
    /// 只看這個說話人（名字或 ID）
    #[arg(long)]
    speaker: Vec<String>,
    /// 只看原文或譯文
    #[arg(long, value_enum)]
    layer: Option<LayerArg>,
    #[arg(long)]
    language: Vec<String>,
    /// 從這個時間開始，例如 1:30
    #[arg(long)]
    from: Option<String>,
    #[arg(long)]
    to: Option<String>,
    #[arg(short = 'n', long, default_value_t = 20)]
    limit: usize,
    /// 最像的先列，而不是照時間
    #[arg(long)]
    best_first: bool,
    /// 印出原始 JSON 回答
    #[arg(long)]
    json: bool,
}

#[derive(Clone, Copy, ValueEnum)]
enum LayerArg {
    Original,
    Translation,
}

type Result<T> = std::result::Result<T, String>;

fn clock(text: &str) -> Result<i64> {
    text.split(':').try_fold(0.0, |t: f64, p| Some(t * 60.0 + p.parse::<f64>().ok()?)).map(|s| (s * 1000.0) as i64).ok_or_else(|| format!("看不懂的時間：{text}"))
}

pub(crate) fn glossary(paths: &[PathBuf], games: &[String]) -> Result<Glossary> {
    let mut rows = GlossaryRows::default();
    for path in paths {
        let more = ss_files::read_glossary(path, games)?;
        rows.terms.extend(more.terms);
        rows.blocked.extend(more.blocked);
    }
    Ok(Glossary::new(rows))
}

/// Subtitle files below a folder, in a stable order.
fn files(path: &Path, found: &mut Vec<PathBuf>) -> Result<()> {
    if !path.is_dir() {
        found.push(path.into());
        return Ok(());
    }
    let mut list: Vec<PathBuf> = std::fs::read_dir(path).map_err(|e| format!("{}: {e}", path.display()))?.flatten().map(|e| e.path()).collect();
    list.sort();
    for p in list {
        let known = p.extension().and_then(|e| e.to_str()).is_some_and(|e| ["srt", "vtt", "ass", "ssa", "jsonl", "2byteproj"].contains(&e.to_ascii_lowercase().as_str()));
        if p.is_dir() || known {
            files(&p, found)?;
        }
    }
    Ok(())
}

/// Brings an index up to what the files say. Files whose content did not change are not read as subtitles again.
fn refresh(index: &mut Index, sources: &[PathBuf]) -> Result<(usize, usize)> {
    let mut list = Vec::new();
    sources.iter().try_for_each(|s| files(s, &mut list))?;
    let (mut changed, mut kept) = (0, 0);
    for path in &list {
        let stamp = ss_files::stamp(path)?;
        if index.projects().any(|p| p.stamp == stamp) {
            kept += 1;
            continue;
        }
        let mut source = ss_files::read(path)?;
        source.info.epoch = "file".into();
        source.info.revision = index.project(&source.info.project_id).map_or(1, |p| p.revision + 1);
        match index.reconcile(source.info, source.rows) {
            Applied::Applied { .. } => changed += 1,
            other => return Err(format!("{}: {other:?}", path.display())),
        }
    }
    Ok((changed, kept))
}

fn load(sources: &[PathBuf]) -> Result<Index> {
    if let [one] = sources {
        if one.extension().is_some_and(|e| e == "ssidx") {
            return Index::open(one).map_err(|e| format!("{}: {e}；請重新執行 subsearch index", one.display()));
        }
    }
    let mut index = Index::new();
    refresh(&mut index, sources)?;
    Ok(index)
}

fn scope(common: &Common, index: &Index) -> Result<Scope> {
    let speakers = (!common.speaker.is_empty()).then(|| {
        let named = index.projects().flat_map(|p| &p.speakers).filter(|s| common.speaker.contains(&s.name)).map(|s| s.id.clone());
        named.chain(common.speaker.iter().cloned()).collect()
    });
    let layer = common.layer.map(|l| vec![match l { LayerArg::Original => Layer::Original, LayerArg::Translation => Layer::Translation }]);
    Ok(Scope {
        speakers, layers: layer, languages: (!common.language.is_empty()).then(|| common.language.clone()),
        from_ms: common.from.as_deref().map(clock).transpose()?, to_ms: common.to.as_deref().map(clock).transpose()?, ..Default::default()
    })
}

fn answer(engine: &Engine, query: &Query, common: &Common) -> Result<()> {
    let answer = engine.search(query, None);
    if common.json {
        println!("{}", serde_json::to_string_pretty(&answer).unwrap());
    } else {
        show::answer(&answer, &engine.index());
    }
    if answer.status == Status::Ok { Ok(()) } else { Err(answer.error.unwrap_or_default()) }
}

fn go(command: Command) -> Result<()> {
    match command {
        Command::Index { sources, out } => {
            let start = Instant::now();
            let mut index = if out.exists() {
                Index::open(&out).or_else(|e| match e {
                    // An index is only a cache: made by another version or damaged, it is made again.
                    ss_core::store::OpenError::Io(e) => Err(format!("{}: {e}", out.display())),
                    e => { eprintln!("{}: {e}；重新建立", out.display()); Ok(Index::new()) }
                })?
            } else {
                Index::new()
            };
            let (changed, kept) = refresh(&mut index, &sources)?;
            if index.stats().should_compact {
                index.compact();
            }
            let size = index.save(&out).map_err(|e| format!("{}: {e}", out.display()))?;
            println!("{}：{} 個工程、{} 條文字，讀入 {changed} 個檔案，{kept} 個沒有變動；{:.1} MB，{:.2} 秒", out.display(), index.stats().projects,
                index.len(), size as f64 / 1e6, start.elapsed().as_secs_f64());
            Ok(())
        }
        Command::Search { text, sources, how, common } => {
            let engine = Engine::new(load(&sources)?, glossary(&common.glossary, &common.game)?);
            let scope = scope(&common, &engine.index())?;
            let order = if common.best_first { Order::Relevance } else { Order::Time };
            answer(&engine, &Query { scope, order, limit: common.limit, ..Query::new(how.node(&text)) }, &common)
        }
        Command::Ask { question, sources, at, key, common } => {
            let engine = Engine::new(load(&sources)?, glossary(&common.glossary, &common.game)?);
            let moment = Moment { project_id: None, at_ms: at.as_deref().map(clock).transpose()?, key, scope: scope(&common, &engine.index())? };
            let read = engine.understand(&question, &moment);
            if !common.json {
                println!("{}{}", read.explain.join("；"), if read.sure { "" } else { "（這句話不完全懂，只照關鍵詞找）" });
            }
            answer(&engine, &Query { limit: common.limit, ..read.query }, &common)
        }
        Command::Query { file, sources, common } => {
            let text = if file.as_os_str() == "-" { std::io::read_to_string(std::io::stdin()) } else { std::fs::read_to_string(&file) }.map_err(|e| e.to_string())?;
            let query: Query = serde_json::from_str(&text).map_err(|e| format!("查詢格式不對：{e}"))?;
            let engine = Engine::new(load(&sources)?, glossary(&common.glossary, &common.game)?);
            answer(&engine, &query, &common)
        }
        Command::Replace { text, replacement, source, how, common, confirm, out } => replace(&text, &replacement, &source, &how, &common, confirm, out),
        Command::Serve { index, glossary: paths } => service::serve(index, &paths),
        Command::Rows { source } => {
            ss_files::read(&source)?.rows.iter().for_each(|r| println!("{}", serde_json::to_string(r).unwrap()));
            Ok(())
        }
        Command::Stats { sources } => {
            println!("{}", serde_json::to_string_pretty(&load(&sources)?.stats()).unwrap());
            Ok(())
        }
        Command::Check { sources } => check(&load(&sources)?),
    }
}

fn replace(text: &str, to: &str, source: &Path, how: &How, common: &Common, confirm: Vec<String>, out: Option<PathBuf>) -> Result<()> {
    let file = ss_files::read(source)?;
    let mut index = Index::new();
    let project_id = file.info.project_id.clone();
    let expect = vec![ss_core::query::Expect { project_id: project_id.clone(), epoch: String::new(), revision: 0 }];
    index.reconcile(file.info, file.rows.clone());
    let engine = Engine::new(index, glossary(&common.glossary, &common.game)?);
    let ask = ReplaceAsk { find: how.node(text), replacement: to.into(), scope: scope(common, &engine.index())?, expect };
    let plan = engine.plan(&ask, None);
    if let Some(e) = &plan.error {
        return Err(e.clone());
    }
    if common.json && confirm.is_empty() {
        println!("{}", serde_json::to_string_pretty(&plan).unwrap());
        return Ok(());
    }
    show::plan(&plan, common.limit);
    if confirm.is_empty() {
        println!("\n還沒有改任何東西。確認後加上：--confirm 原文 --out 新檔案");
        return Ok(());
    }
    // The file is read again: it is the authority, not what the plan remembers.
    let now = ss_files::read(source)?;
    let texts: HashMap<String, Current> = now.rows.iter().map(|r| (r.key(), Current { text: r.text.clone(), protect: r.protect.clone() })).collect();
    let done = finish(&plan, &Confirm { plan_id: plan.plan_id.clone(), surfaces: confirm, ..Default::default() }, |_, key| texts.get(key).cloned());
    if let Some(e) = done.error {
        return Err(e);
    }
    if source.extension().is_some_and(|e| e == "2byteproj") || common.json {
        // A project is only changed by the Studio, through its own undo and checks.
        println!("{}", serde_json::to_string_pretty(&done).unwrap());
        return if out.is_some() { Err("不寫工程檔；請把上面的 values 交給 Studio 的 submit_text_changes".into()) } else { Ok(()) };
    }
    let out = out.ok_or("要寫到哪個新檔案？請加 --out")?;
    let new: HashMap<&str, &str> = done.values.iter().map(|v| (v.key.as_str(), v.after.as_str())).collect();
    let mut rows = now.rows;
    rows.iter_mut().for_each(|r| if let Some(text) = new.get(r.key().as_str()) { r.text = text.to_string() });
    match out.extension().and_then(|e| e.to_str()) {
        Some("srt") => ss_files::write_srt(&out, &rows)?,
        Some("jsonl") => ss_files::write_rows(&out, &rows)?,
        _ => return Err("新檔案要是 .srt 或 .jsonl".into()),
    }
    println!("\n改了 {} 條裡的 {} 處，寫到 {}；{} 沒有動", done.values.len(), done.places, out.display(), source.display());
    Ok(())
}

/// Two hundred questions made of the captions themselves, answered with the index and without it.
fn check(index: &Index) -> Result<()> {
    let none = Glossary::default();
    let texts: Vec<String> = index.projects().flat_map(|p| index.rows(&p.project_id)).map(|r| r.text).collect();
    let step = (texts.len() / 50).max(1);
    let mut asked = 0;
    for text in texts.iter().step_by(step) {
        let chars: Vec<char> = text.chars().collect();
        let from = asked % chars.len().max(1);
        let piece: String = chars[from..chars.len().min(from + 2 + asked % 4)].iter().collect();
        for how in [Preset::Exact, Preset::Find, Preset::Smart, Preset::All] {
            let query = Query { limit: 10_000, ..Query::text(&piece, how) };
            let (fast, slow) = (ss_core::run(index, &none, &query, None, Default::default), run_scan(index, &none, &query));
            if fast.results != slow.results || fast.total != slow.total {
                return Err(format!("索引和掃描的答案不同：{piece:?} {how:?}（{} 與 {}）；請重建索引", fast.total, slow.total));
            }
            asked += 1;
        }
    }
    println!("{asked} 個查詢，索引和逐條掃描的答案都一樣");
    Ok(())
}

fn main() -> ExitCode {
    match go(Cli::parse().command) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("{e}");
            ExitCode::FAILURE
        }
    }
}
