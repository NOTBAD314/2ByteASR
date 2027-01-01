use super::*;
use std::path::{Path, PathBuf};

fn bundled() -> String {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../assets/fonts")
        .to_string_lossy()
        .into_owned()
}

#[test]
fn bundled_cjk_hangul_kana_emoji_and_astral_clusters_have_ink() {
    let mut fonts = Fonts::new(&[bundled()]).unwrap();
    fn thread_safe<T: Send + Sync>() {}
    thread_safe::<Fonts>();
    assert_eq!(fonts.catalog.bytes_loaded, 0);
    let text = "😀𠮷野家简體한글デあい";
    let line = fonts.shape(text, "思源黑体", false, 64., 0.).unwrap();
    assert_eq!(
        line.glyphs.iter().map(|g| g.cluster).collect::<Vec<_>>(),
        text.char_indices().map(|(i, _)| i).collect::<Vec<_>>()
    );
    assert_eq!(
        line.width,
        line.glyphs.iter().map(|g| g.advance).sum::<f32>()
    );
    assert!(line.ascent > 0. && line.descent > 0.);
    for g in &line.glyphs {
        assert_eq!(g.mask.alpha.len(), (g.mask.width * g.mask.height) as usize);
        assert!(g.mask.alpha.contains(&255));
        assert!(g.mask.alpha.iter().any(|&a| a != 0 && a != 255));
        assert!(g.y < 0. && g.advance > 0.);
    }
    assert_ne!(line.glyphs[1].mask.alpha, line.glyphs[2].mask.alpha);
}

#[test]
fn kerning_ligatures_combining_marks_and_tracking_retain_source_offsets() {
    let mut fonts = Fonts::new(&[bundled()]).unwrap();
    let mut shape = |text, spacing| {
        fonts
            .shape(text, "Source Han Sans SC", false, 64., spacing)
            .unwrap()
    };
    assert!(shape("AV", 0.).width < shape("A", 0.).width + shape("V", 0.).width);
    let ligature = shape("ffi", 0.);
    assert_eq!(ligature.glyphs.len(), 1);
    let tracked = shape("ffi", 2.);
    assert_eq!(tracked.glyphs.len(), 3);
    let line = shape("A\u{301} B", 0.);
    assert_eq!(
        line.glyphs.iter().map(|g| g.cluster).collect::<Vec<_>>(),
        [0, 3, 4]
    );
    assert!(line.glyphs[1].mask.alpha.iter().all(|&a| a == 0));
    assert!(line.glyphs[1].advance > 0.);
    let spaced = shape("A\u{301} B", 3.);
    assert!((spaced.width - line.width - 6.).abs() < 0.001);
}

#[test]
fn real_heavy_face_variable_weight_and_cache_key() {
    let mut fonts = Fonts::new(&[bundled()]).unwrap();
    let mut first = |family, bold, px| {
        fonts.shape("A", family, bold, px, 0.).unwrap().glyphs[0]
            .mask
            .clone()
    };
    let medium = first("思源黑体", false, 64.);
    let heavy = first("Source Han Sans SC", true, 64.);
    assert_eq!(heavy.id, first("Source Han Sans SC Heavy", false, 64.).id);
    assert_eq!(heavy.id, first("思源黑体 Medium", true, 64.).id);
    assert_eq!(heavy.id, first("sans-serif", true, 64.).id);
    assert_ne!(medium.alpha, heavy.alpha);
    assert!(Arc::ptr_eq(
        &medium,
        &first("Source Han Sans SC Medium", false, 64.)
    ));
    assert_ne!(medium.id, first("Source Han Sans SC", false, 80.).id);
    assert_ne!(
        first("Orbitron", true, 64.).alpha,
        first("Orbitron", false, 64.).alpha
    );
    let old_id = medium.id;
    fonts.masks.bytes = MAX_MASK_BYTES;
    fonts
        .shape("B", "Source Han Sans SC", false, 64., 0.)
        .unwrap();
    let new = fonts
        .shape("A", "Source Han Sans SC", false, 64., 0.)
        .unwrap();
    assert_eq!(old_id, new.glyphs[0].mask.id);
    assert!(!Arc::ptr_eq(&medium, &new.glyphs[0].mask));
    assert_eq!(medium.alpha, new.glyphs[0].mask.alpha);
}

#[test]
fn explicit_fallback_order_and_missing_glyph_error() {
    let root = PathBuf::from(bundled());
    let file = |name: &str| root.join(name).to_string_lossy().into_owned();
    let mono = file("JetBrainsMono-Regular.ttf");
    let han = file("SourceHanSansSC-Medium.otf");
    let mut fonts = Fonts::new(&[mono.clone(), han]).unwrap();
    let line = fonts.shape("字A", "Missing", false, 64., 0.).unwrap();
    assert_eq!(line.glyphs[0].advance, 64.);
    assert_eq!(
        line.glyphs[1].mask.alpha,
        fonts
            .shape("A", "JetBrains Mono", false, 64., 0.)
            .unwrap()
            .glyphs[0]
            .mask
            .alpha
    );
    let mut mono = Fonts::new(&[mono]).unwrap();
    assert!(
        mono.shape("𠮷", "", false, 64., 0.)
            .unwrap_err()
            .contains("U+20BB7")
    );
    assert!(mono.shape("A", "", false, f32::NAN, 0.).is_err());
    assert!(mono.shape("A\nB", "", false, 64., 0.).is_err());
    assert!(Fonts::new(&[]).is_err());
}

#[cfg(windows)]
#[test]
fn supplied_windows_emoji_and_ttc_face_override_generic_fallback() {
    let Some(root) = std::env::var_os("WINDIR") else {
        return;
    };
    let dir = PathBuf::from(root).join("Fonts");
    let emoji = dir.join("seguiemj.ttf");
    let yahei = dir.join("msyh.ttc");
    if !emoji.is_file() || !yahei.is_file() {
        return;
    }
    let mut fonts = Fonts::new(&[
        bundled(),
        emoji.to_string_lossy().into_owned(),
        yahei.to_string_lossy().into_owned(),
    ])
    .unwrap();
    let line = fonts
        .shape("😀𠮷野家", "Microsoft YaHei UI", false, 64., 0.)
        .unwrap();
    assert_eq!(line.glyphs.len(), 4);

    // Compare actual masks against independently opened files and TTC index.
    let direct = |file: &Path, index, ch| {
        let face = skrifa::Font::new(std::fs::read(file).unwrap(), index).unwrap();
        let gid = face.charmap().map_unicode(ch).unwrap();
        raster(&ScalerFont::unhinted(face, Some(64.)), gid, 1, false)
            .unwrap()
            .mask
    };
    assert_eq!(line.glyphs[0].mask.alpha, direct(&emoji, 0, '😀').alpha);
    assert_eq!(line.glyphs[2].mask.alpha, direct(&yahei, 1, '野').alpha);
}

#[test]
fn flags_are_single_color_glyphs_even_without_a_system_emoji_font() {
    let mut fonts = Fonts::new(&[bundled()]).unwrap();
    let text = "🇨🇳🇯🇵🇬🇧";
    let flags = fonts.shape(text, "", false, 80., 1.).unwrap();
    assert_eq!(flags.glyphs.len(), 3);
    for (i, g) in flags.glyphs.iter().enumerate() {
        assert_eq!(g.cluster, i * 8);
        assert!(g.advance > 40.);
        check_color(&g.mask);
    }
    assert_ne!(flags.glyphs[0].mask.id, flags.glyphs[1].mask.id);
}

fn check_color(mask: &Mask) {
    let rgba = mask.rgba.as_ref().expect("color glyph");
    assert_eq!(rgba.len(), mask.alpha.len() * 4);
    assert!(
        rgba.as_chunks::<4>()
            .0
            .iter()
            .zip(&mask.alpha)
            .all(|(c, &a)| c[3] == a && c[..3].iter().all(|&v| v <= a))
    );
    assert!(
        rgba.as_chunks::<4>()
            .0
            .iter()
            .any(|&[r, g, b, a]| a > 200 && (r.abs_diff(g) > 45 || g.abs_diff(b) > 45))
    );
}

#[cfg(windows)]
#[test]
fn supplied_color_emoji_join_and_text_variation() {
    let font = PathBuf::from(std::env::var_os("WINDIR").unwrap()).join("Fonts/seguiemj.ttf");
    if !font.is_file() {
        return;
    }
    let mut fonts = Fonts::new(&[bundled(), font.to_string_lossy().into_owned()]).unwrap();
    for text in ["👩🏽‍💻", "👍🏽", "👨‍👩‍👧‍👦", "🏳️‍🌈", "❤️", "🇺🇸", "😀"]
    {
        let line = fonts.shape(text, "", false, 80., 1.).unwrap();
        assert!(!line.glyphs.is_empty());
        assert!(
            line.width > 40. && line.width < 160.,
            "{text}: {}",
            line.width
        );
        if text != "👨‍👩‍👧‍👦" {
            assert_eq!(line.glyphs.len(), 1, "{text}");
        }
        for g in &line.glyphs {
            assert_eq!(g.cluster, 0);
            check_color(&g.mask);
        }
    }
    let text = fonts.shape("❤︎", "", false, 80., 0.).unwrap();
    assert_eq!(text.glyphs.len(), 1);
    assert!(text.glyphs[0].mask.rgba.is_none());
}

#[test]
fn sbix_png_strike_uses_bottom_left_origin_and_preserves_alpha() {
    use skrifa::font::{Blob, TableFunction};
    use skrifa::raw::FontRef;
    let source = FontRef::new(include_bytes!("../../fonts/NotoColorEmoji-flagsonly.ttf")).unwrap();
    let count = source
        .table_data(Tag::new(b"maxp"))
        .unwrap()
        .read_at::<u16>(4)
        .unwrap();
    let mut icon = tiny_skia::Pixmap::new(4, 2).unwrap();
    icon.fill(tiny_skia::Color::from_rgba8(255, 0, 0, 128));
    let png = icon.encode_png().unwrap();
    // Build a real sbix strike in memory, with one PNG and a dupe reference.
    let mut sbix = vec![0, 1, 0, 1, 0, 0, 0, 1, 0, 0, 0, 12, 0, 16, 0, 72];
    let start = 4 + (u32::from(count) + 1) * 4;
    let end = start + 8 + png.len() as u32;
    for i in 0..=count {
        let offset = match i {
            0 | 1 => start,
            2 => end,
            _ => end + 10,
        };
        sbix.extend(offset.to_be_bytes());
    }
    sbix.extend(b"\x00\x01\x00\x03png ");
    sbix.extend(png);
    sbix.extend(b"\x00\x00\x00\x00dupe\x00\x01");
    let tables = TableFunction::new(Arc::new(move |tag| {
        if tag == Tag::new(b"sbix") {
            return Some(Blob::from(sbix.clone()));
        }
        if tag == Tag::new(b"CBDT") || tag == Tag::new(b"CBLC") {
            return None;
        }
        Some(Blob::from(source.table_data(tag)?.as_bytes().to_vec()))
    }));
    let font = skrifa::Font::new(tables, 0).unwrap();
    let s = ScalerFont::unhinted(font, Some(32.));
    for id in [1, 2] {
        let glyph = raster(&s, GlyphId::new(id), u64::from(id), false).unwrap();
        assert_eq!((glyph.left, glyph.top), (2., -10.));
        assert_eq!((glyph.mask.width, glyph.mask.height), (8, 4));
        let colors = glyph.mask.rgba.as_ref().unwrap();
        assert!(colors.as_chunks::<4>().0.contains(&[128, 0, 0, 128]));
    }
}

#[cfg(windows)]
#[test]
fn colr_v0_and_v1_each_paint_palette_colors() {
    use skrifa::font::glyph::color::ColorVersion;
    let path = PathBuf::from(std::env::var_os("WINDIR").unwrap()).join("Fonts/seguiemj.ttf");
    if !path.is_file() {
        return;
    }
    let font = skrifa::Font::new(std::fs::read(path).unwrap(), 0).unwrap();
    let id = font.charmap().map_unicode('😀').unwrap();
    let scale = 96. / font.units_per_em() as f32;
    let scaler = ScalerFont::unhinted(font.clone(), Some(96.));
    for version in [ColorVersion::V0, ColorVersion::V1] {
        if let Some(glyph) = font.color_glyphs().get_with_version(id, version) {
            let raster = color::paint(&scaler, &glyph, scale, 1).unwrap();
            println!(
                "tested Segoe UI Emoji {version:?} with {}x{} pixels",
                raster.mask.width, raster.mask.height
            );
            check_color(&raster.mask);
        }
    }
}

#[test]
fn unsupported_joiner_does_not_emit_separate_icons() {
    let mut fonts = Fonts::new(&[bundled()]).unwrap();
    assert_eq!(
        fonts
            .shape("😀😀", "", false, 52., 0.)
            .unwrap()
            .glyphs
            .len(),
        2
    );
    assert!(
        fonts
            .shape("😀‍😀", "", false, 52., 0.)
            .unwrap_err()
            .contains("unshaped caption emoji sequence")
    );
}
