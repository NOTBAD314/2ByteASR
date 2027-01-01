//! Ordered font discovery, name matching and lazy loading.
use harfrust::{Buffer, BufferFlags, Script, ShapeOptions, ShaperFont};
use skrifa::font::Blob;
use skrifa::raw::{
    FontData, FontRead, TTCHeader, TableDirectory,
    tables::{name::Name, os2::Os2},
};
use skrifa::string::{LocalizedStrings, StringId};
use skrifa::{Font, Tag};
use std::fs::{self, File};
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use unicode_properties::emoji::{self, EmojiStatus, UnicodeEmoji};
use unicode_segmentation::UnicodeSegmentation;

const MAX_FILES: usize = 128;
const MAX_FACES: usize = 256;
const MAX_FONT_BYTES: usize = 192 << 20;

struct Source {
    path: PathBuf,
    len: usize,
    blob: Option<Blob>,
}

struct Face {
    source: usize,
    index: u32,
    names: Vec<String>,
    weight: u16,
    font: Option<Font>,
    color: bool,
}

fn normalized(s: &str) -> String {
    s.chars()
        .filter(|c| c.is_alphanumeric())
        .flat_map(char::to_lowercase)
        .collect()
}

// Only read the table directories, 'name' and 'OS/2' at discovery time.
// Large CJK font data is read once, and only for faces tried by a run.
fn read_at(file: &mut File, offset: u32, len: usize) -> Option<Vec<u8>> {
    file.seek(SeekFrom::Start(u64::from(offset))).ok()?;
    let mut bytes = vec![0; len];
    file.read_exact(&mut bytes).ok()?;
    Some(bytes)
}

fn discover(path: &Path, source: usize, faces: &mut Vec<Face>) -> Option<Source> {
    let mut file = File::open(path).ok()?;
    let len = usize::try_from(file.metadata().ok()?.len()).ok()?;
    if !(12..=64 << 20).contains(&len) {
        return None;
    }
    let head = read_at(&mut file, 0, len.min(4096))?;
    let offsets = if head.starts_with(b"ttcf") {
        let header = TTCHeader::read(FontData::new(&head)).ok()?;
        header
            .table_directory_offsets()
            .iter()
            .take(32)
            .map(|v| v.get())
            .collect::<Vec<_>>()
    } else {
        vec![0]
    };
    let start = faces.len();
    for (index, offset) in offsets.into_iter().enumerate() {
        let Some(size) = len.checked_sub(offset as usize) else {
            continue;
        };
        let Some(data) = read_at(&mut file, offset, size.min(4096)) else {
            continue;
        };
        let Ok(directory) = TableDirectory::read(FontData::new(&data)) else {
            continue;
        };
        let table = |file: &mut File, tag| {
            let record = directory
                .table_records()
                .iter()
                .find(|t| t.tag() == Tag::new(tag))?;
            let size = record.length() as usize;
            if size > 512 * 1024 {
                return None;
            }
            read_at(file, record.offset(), size)
        };
        let Some(data) = table(&mut file, b"name") else {
            continue;
        };
        let Ok(name) = Name::read(FontData::new(&data)) else {
            continue;
        };
        let mut names = Vec::new();
        for id in [
            StringId::TYPOGRAPHIC_FAMILY_NAME,
            StringId::FAMILY_NAME,
            StringId::FULL_NAME,
            StringId::POSTSCRIPT_NAME,
        ] {
            for label in LocalizedStrings::from_name_table(name.clone(), id).take(32) {
                let key = normalized(&label.chars().take(128).collect::<String>());
                if !key.is_empty() && !names.contains(&key) {
                    names.push(key);
                }
            }
        }
        let weight = table(&mut file, b"OS/2")
            .and_then(|bytes| Some(Os2::read(FontData::new(&bytes)).ok()?.us_weight_class()))
            .unwrap_or(400);
        faces.push(Face {
            source,
            index: index as u32,
            names,
            weight,
            font: None,
            color: directory.table_records().iter().any(|r| {
                [Tag::new(b"COLR"), Tag::new(b"CBDT"), Tag::new(b"sbix")].contains(&r.tag())
            }),
        });
    }
    (faces.len() > start).then(|| Source {
        path: path.to_owned(),
        len,
        blob: None,
    })
}

fn font_file(path: &Path) -> bool {
    path.extension().is_some_and(|ext| {
        matches!(
            ext.to_ascii_lowercase().to_str(),
            Some("ttf" | "otf" | "ttc" | "otc")
        )
    })
}

fn paths(dirs: &[String]) -> Result<Vec<PathBuf>, String> {
    if dirs.len() > MAX_FILES {
        return Err("too many caption font paths".into());
    }
    let mut out = Vec::new();
    for value in dirs {
        let path = Path::new(value);
        if path.is_dir() {
            let mut files = fs::read_dir(path)
                .map_err(|e| e.to_string())?
                .flatten()
                .map(|e| e.path())
                .filter(|p| font_file(p) && p.is_file())
                .take(MAX_FILES + 1)
                .collect::<Vec<_>>();
            // Prefer the bundled sans family for unspecified fonts, not the
            // alphabetically first (pixel-art) font. Preserve caller path order.
            files.sort_by_cached_key(|p| {
                let name = p.file_name().unwrap_or_default().to_ascii_lowercase();
                let order = match name.to_str() {
                    Some("sourcehansanssc-medium.otf") => 0,
                    Some("sourcehansanssc-heavy.otf") => 1,
                    Some("maokenassortedsans.otf") => 2,
                    _ => 3,
                };
                (order, name, p.clone())
            });
            out.extend(files);
        } else if font_file(path) && path.is_file() {
            out.push(path.to_owned());
        }
        if out.len() > MAX_FILES {
            return Err("caption font directory too large; pass individual files".into());
        }
    }
    Ok(out)
}

pub(super) struct Instance {
    pub font: Font,
    pub synthetic: bool,
    pub variant_bold: bool,
}

pub(super) struct Run {
    pub face: usize,
    pub script: Script,
    pub start: usize,
    pub text_only: bool,
    pub emoji: bool,
}

// Some Windows emoji fonts map both regional letters but never combine them.
// Prefer supplied fonts that actually shape a single glyph. The embedded OFL
// face covers only regional pairs and cannot affect other fallback choices.
fn flags() -> &'static Font {
    static FLAGS: OnceLock<Font> = OnceLock::new();
    FLAGS.get_or_init(|| {
        Font::new(
            include_bytes!("../../fonts/NotoColorEmoji-flagsonly.ttf").to_vec(),
            0,
        )
        .expect("embedded regional flag font")
    })
}

fn combined(font: &Font, cluster: &str) -> bool {
    let mut b = Buffer::new();
    b.set_flags(BufferFlags::REMOVE_DEFAULT_IGNORABLES);
    b.push_str(cluster);
    b.guess_segment_properties();
    harfrust::shape(&ShaperFont::new(font), &mut b, ShapeOptions::new()).is_ok()
        && b.glyph_infos().iter().all(|g| g.glyph_id != 0 && g.cluster == 0)
        // Segoe builds families from positioned subglyphs, not a ligature.
        && (b.glyph_infos().len() == 1 || (cluster.chars().any(emoji::is_zwj)
            && b.glyph_positions().iter().any(|p| p.x_advance == 0 && p.x_offset != 0)))
}

fn emoji_cluster(cluster: &str) -> bool {
    use EmojiStatus::*;
    cluster.chars().any(|c| {
        emoji::is_emoji_presentation_selector(c)
            || c == '\u{20e3}'
            || matches!(
                c.emoji_status(),
                EmojiPresentation
                    | EmojiPresentationAndModifierBase
                    | EmojiPresentationAndEmojiComponent
                    | EmojiPresentationAndModifierAndEmojiComponent
            )
    })
}

fn ignorable(ch: char) -> bool {
    matches!(ch, '\u{061c}' | '\u{200b}'..='\u{200f}' | '\u{202a}'..='\u{202e}'
        | '\u{2060}'..='\u{2069}' | '\u{fe00}'..='\u{fe0f}' | '\u{feff}'
        | '\u{e0020}'..='\u{e007f}' | '\u{e0100}'..='\u{e01ef}')
}

pub(super) struct Catalog {
    sources: Vec<Source>,
    faces: Vec<Face>,
    pub(super) bytes_loaded: usize,
}

impl Catalog {
    pub(super) fn new(dirs: &[String]) -> Result<Self, String> {
        let mut sources = Vec::new();
        let mut faces = Vec::new();
        for path in paths(dirs)? {
            if sources.iter().any(|source: &Source| source.path == path) {
                continue;
            }
            if let Some(source) = discover(&path, sources.len(), &mut faces) {
                sources.push(source);
            }
            if faces.len() > MAX_FACES {
                return Err("too many caption font faces".into());
            }
        }
        if faces.is_empty() {
            return Err("no readable caption fonts in the supplied paths".into());
        }
        Ok(Self {
            sources,
            faces,
            bytes_loaded: 0,
        })
    }

    fn load(&mut self, id: usize) -> Result<&Font, String> {
        let face = &mut self.faces[id];
        if face.font.is_none() {
            let source = &mut self.sources[face.source];
            if source.blob.is_none() {
                if self.bytes_loaded + source.len > MAX_FONT_BYTES {
                    return Err("caption font memory limit exceeded".into());
                }
                let mut data = vec![0; source.len];
                File::open(&source.path)
                    .and_then(|mut f| f.read_exact(&mut data))
                    .map_err(|e| e.to_string())?;
                self.bytes_loaded += data.len();
                source.blob = Some(Blob::from(data));
            }
            let blob = source.blob.as_ref().ok_or("missing font source")?;
            face.font = Font::new(blob.clone(), face.index);
        }
        face.font.as_ref().ok_or_else(|| "invalid font face".into())
    }

    fn priority(&self, family: &str, bold: bool) -> Vec<usize> {
        let families = family
            .split(',')
            .take(8)
            .map(|part| {
                let mut key = normalized(part);
                if matches!(key.as_str(), "" | "sansserif" | "systemui") {
                    return self.faces[0].names.first().cloned().unwrap_or_default();
                }
                if bold && key.ends_with("medium") {
                    key.truncate(key.len() - "medium".len());
                }
                let alias = key
                    .replace("思源黑体", "sourcehansans")
                    .replace("思源黑體", "sourcehansans")
                    .replace("sourcehansanscn", "sourcehansanssc");
                match alias.as_str() {
                    "sourcehansans" => "sourcehansanssc".into(),
                    "sourcehansansheavy" => "sourcehansansscheavy".into(),
                    "sourcehansansmedium" => "sourcehansansscmedium".into(),
                    "站酷快乐体" => "zcoolkuaile".into(),
                    _ => alias,
                }
            })
            .collect::<Vec<_>>();
        let mut order = (0..self.faces.len()).collect::<Vec<_>>();
        order.sort_by_cached_key(|&i| {
            let face = &self.faces[i];
            let rank = families
                .iter()
                .position(|family| face.names.contains(family));
            let target = if bold { 700 } else { 400 };
            // Weight only breaks ties among matching faces. A caller's first
            // fallback remains ahead of other families of the same weight.
            (
                rank.unwrap_or(usize::MAX),
                rank.map(|_| (bold && face.weight < 600, face.weight.abs_diff(target))),
            )
        });
        order
    }

    fn choose(&mut self, cluster: &str, order: &[usize], emoji: bool) -> Result<usize, String> {
        let regional =
            cluster.chars().count() == 2 && cluster.chars().all(emoji::is_regional_indicator);
        let sequence = emoji
            && cluster
                .chars()
                .filter(|&c| !emoji::is_emoji_presentation_selector(c))
                .count()
                > 1;
        // Emoji candidates are sorted by color support. Look up a regional
        // pair once, after supplied color fonts and before monochrome ones.
        let mut pending_flag = regional;
        for &id in order {
            if pending_flag && !self.faces[id].color {
                pending_flag = false;
                if combined(flags(), cluster) {
                    return Ok(MAX_FACES);
                }
            }
            let font = self.load(id)?;
            let cmap = font.charmap();
            if cluster
                .chars()
                .all(|ch| ignorable(ch) || cmap.map_unicode(ch).is_some())
                && (!sequence || combined(font, cluster))
            {
                return Ok(id);
            }
        }
        if pending_flag && combined(flags(), cluster) {
            return Ok(MAX_FACES);
        }
        let codes = cluster
            .chars()
            .take(6)
            .map(|c| format!("U+{:04X}", c as u32))
            .collect::<Vec<_>>();
        let reason = if sequence {
            "unshaped caption emoji sequence"
        } else {
            "missing caption glyph"
        };
        Err(format!("{reason} for {}", codes.join(" ")))
    }

    pub(super) fn instance(&mut self, id: usize, bold: bool) -> Result<Instance, String> {
        if id == MAX_FACES {
            return Ok(Instance {
                font: flags().clone(),
                synthetic: false,
                variant_bold: false,
            });
        }
        let font = self.load(id)?;
        let variable = font.axes().get_by_tag(Tag::new(b"wght")).is_some();
        let font = if variable {
            font.instance_builder()
                .variations([("wght", if bold { 700.0 } else { 400.0 })])
                .build()
        } else {
            font.clone()
        };
        let synthetic = bold && !variable && self.faces[id].weight < 600;

        Ok(Instance {
            font,
            synthetic,
            variant_bold: synthetic || (bold && variable),
        })
    }

    pub(super) fn runs(
        &mut self,
        text: &str,
        family: &str,
        bold: bool,
    ) -> Result<Vec<Run>, String> {
        let order = self.priority(family, bold);
        // Some display fonts assign pictographs to unrelated artwork. Prefer
        // the supplied emoji face for emoji presentation, never the OS registry.
        let mut emoji_order = order.clone();
        emoji_order.sort_by_key(|&id| !self.faces[id].color);
        let mut text_order = order.clone();
        text_order.sort_by_key(|&id| self.faces[id].color);
        let mut runs = Vec::<Run>::new();
        for (start, cluster) in text.grapheme_indices(true) {
            let text_only = cluster.contains('\u{fe0e}');
            let emoji = !text_only && emoji_cluster(cluster);
            let preference = if emoji {
                &emoji_order
            } else if text_only {
                &text_order
            } else {
                &order
            };
            let face = self.choose(cluster, preference, emoji)?;
            let script = cluster
                .chars()
                .map(|ch| harfrust::unicode::script(ch as u32))
                .find(|s| !matches!(*s, Script::COMMON | Script::INHERITED | Script::UNKNOWN))
                .unwrap_or(Script::COMMON);
            if let Some(previous) = runs.last_mut().filter(|prev| {
                prev.face == face
                    && prev.text_only == text_only
                    && prev.emoji == emoji
                    && (prev.script == script
                        || script == Script::COMMON
                        || prev.script == Script::COMMON)
            }) {
                if previous.script == Script::COMMON {
                    previous.script = script;
                }
                continue;
            }
            runs.push(Run {
                face,
                script,
                start,
                text_only,
                emoji,
            });
        }

        Ok(runs)
    }
}
