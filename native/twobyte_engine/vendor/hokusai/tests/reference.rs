//! The trimmed engine against two sets of reference pictures, with the tolerance hokusai publishes
//! (mean absolute difference at most 0.5 of 255):
//!
//! - `fixtures/`: upstream's own nine, drawn by the C library libmypaint;
//! - `presets/`: the brushes 2ByteASR ships (`assets/brushes`), drawn by upstream hokusai at the
//!   commit named in ../README.md with the stroke of its `cargo xtask brush-pack-report`.
//!
//! A brush that smudges is drawn over coloured stripes instead of nothing.
//!
//! libmypaint's random sequences (seed 1000, and the C library's for sampling) are used here; the application paints with the counted
//! one, see `rng.rs`.

use std::collections::HashMap;
use std::path::{Path, PathBuf};

use hokusai::brushmodes::PreparedDab;
use hokusai::smudge::smudges;
use hokusai::{myb, Brush, BrushState, Bucket, Canvas, Dab, Smudge, TilePixels, TiledSurface, TILE_SIZE};

const TOLERANCE: f64 = 0.5;

#[derive(Default)]
struct Tiles(HashMap<(i32, i32), Box<TilePixels>>, Bucket);

struct Below<'a>(&'a HashMap<(i32, i32), Box<TilePixels>>);

impl Canvas for Below<'_> {
    fn tile(&self, tx: i32, ty: i32) -> Option<&TilePixels> {
        self.0.get(&(tx, ty)).map(|tile| &**tile)
    }
}

impl TiledSurface for Tiles {
    fn smudge_dab(&mut self, dab: &Dab, smudge: &Smudge) -> bool {
        let loaded = self.1.load(dab, smudge, &Below(&self.0));
        loaded.is_some_and(|dab| self.draw_dab(&dab))
    }

    fn draw_dab(&mut self, dab: &Dab) -> bool {
        let Some(prepared) = PreparedDab::new(dab) else { return false };
        let (x0, y0, x1, y1) = prepared.bounds();
        let side = TILE_SIZE as i32;
        for ty in y0.div_euclid(side)..=y1.div_euclid(side) {
            for tx in x0.div_euclid(side)..=x1.div_euclid(side) {
                let tile = self.0.entry((tx, ty)).or_insert_with(|| Box::new([[[0; 4]; TILE_SIZE]; TILE_SIZE]));
                prepared.draw(tile, tx, ty);
            }
        }
        true
    }
}

/// Something to smudge: stripes 40 pixels wide, red, blue, none and a half transparent yellow.
fn ground(tiles: &mut Tiles) {
    for at in (0..3).flat_map(|ty| (0..5).map(move |tx| (tx, ty))) {
        let mut tile = Box::new([[[0; 4]; TILE_SIZE]; TILE_SIZE]);
        for (index, pixel) in tile.iter_mut().flatten().enumerate() {
            *pixel = match (at.0 as usize * TILE_SIZE + index % TILE_SIZE) / 40 % 4 {
                0 => [32768, 3277, 3277, 32768],
                1 => [3277, 6554, 26214, 32768],
                2 => [0; 4],
                _ => [14746, 13107, 0, 16384],
            };
        }
        tiles.0.insert(at, tile);
    }
}

/// Upstream's `hokusai_compat::render`: a warm-up event at the first position, the events
/// `[x, y, pressure, seconds]`, then RGBA over white with the sRGB curve.
fn render(brush: &Brush, width: usize, height: usize, events: &[[f32; 4]]) -> Vec<u8> {
    let mut state = BrushState::default();
    let mut tiles = Tiles::default();
    if smudges(brush) {
        ground(&mut tiles);
    }
    brush.stroke_to(&mut state, &mut tiles, events[0][0], events[0][1], 0.0, 0.0, 0.0, 10.0);
    for [x, y, pressure, seconds] in events {
        brush.stroke_to(&mut state, &mut tiles, *x, *y, *pressure, 0.0, 0.0, f64::from(*seconds));
    }
    let mut out = vec![255u8; width * height * 4];
    for (&(tx, ty), tile) in &tiles.0 {
        for (row, line) in tile.iter().enumerate() {
            for (column, pixel) in line.iter().enumerate() {
                let x = tx * TILE_SIZE as i32 + column as i32;
                let y = ty * TILE_SIZE as i32 + row as i32;
                if x < 0 || y < 0 || x >= width as i32 || y >= height as i32 || pixel[3] == 0 {
                    continue;
                }
                let at = (y as usize * width + x as usize) * 4;
                let white = 1.0 - f32::from(pixel[3]) / 32768.0;
                for channel in 0..3 {
                    let linear = f32::from(pixel[channel]) / 32768.0 + white;
                    let encoded = if linear <= 0.0031308 { linear * 12.92 } else { 1.055 * linear.powf(1.0 / 2.4) - 0.055 };
                    out[at + channel] = (encoded.clamp(0.0, 1.0) * 255.0).round() as u8;
                }
            }
        }
    }
    out
}

fn read_png(path: &Path) -> (usize, usize, Vec<u8>) {
    let file = std::io::BufReader::new(std::fs::File::open(path).unwrap_or_else(|why| panic!("{}: {why}", path.display())));
    let mut reader = png::Decoder::new(file).read_info().unwrap();
    let mut pixels = vec![0; reader.output_buffer_size().unwrap()];
    let info = reader.next_frame(&mut pixels).unwrap();
    assert_eq!((info.color_type, info.bit_depth), (png::ColorType::Rgba, png::BitDepth::Eight), "{}", path.display());
    (info.width as usize, info.height as usize, pixels)
}

fn mean_difference(a: &[u8], b: &[u8]) -> f64 {
    assert_eq!(a.len(), b.len());
    a.iter().zip(b).map(|(x, y)| f64::from(x.abs_diff(*y))).sum::<f64>() / a.len() as f64
}

fn files(folder: &Path, suffix: &str) -> Vec<PathBuf> {
    let mut found: Vec<_> = std::fs::read_dir(folder)
        .unwrap_or_else(|why| panic!("{}: {why}", folder.display()))
        .map(|entry| entry.unwrap().path())
        .filter(|path| path.extension().is_some_and(|ext| ext == suffix))
        .collect();
    found.sort();
    found
}

/// The stroke of upstream's `cargo xtask brush-pack-report`.
fn pack_stroke() -> Vec<[f32; 4]> {
    (0..=40)
        .map(|step| {
            let t = step as f32 / 40.0;
            [
                20.0 + 240.0 * t,
                80.0 + (t * std::f32::consts::PI * 2.0).sin() * 30.0,
                (t * std::f32::consts::PI).sin().max(0.05),
                0.02,
            ]
        })
        .collect()
}

fn here() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
}

#[test]
fn upstream_fixtures_match_libmypaint() {
    let folder = here().join("tests/fixtures");
    let cases = files(&folder, "json");
    assert_eq!(cases.len(), 9);
    for script in cases {
        let value: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(&script).unwrap()).unwrap();
        let name = Path::new(value["brush"].as_str().unwrap()).file_name().unwrap().to_owned();
        let brush = myb::from_str(&std::fs::read_to_string(folder.join(name)).unwrap()).unwrap();
        let events: Vec<[f32; 4]> = serde_json::from_value(value["events"].clone()).unwrap();
        let (width, height, expected) = read_png(&script.with_extension("png"));
        let difference = mean_difference(&render(&brush, width, height, &events), &expected);
        println!("{:28} {difference:.3}", script.file_stem().unwrap().to_string_lossy());
        assert!(difference <= TOLERANCE, "{}: {difference:.3}", script.display());
    }
}

#[test]
fn shipped_brushes_match_upstream_hokusai() {
    let brushes = here()
        .ancestors()
        .map(|folder| folder.join("assets/brushes"))
        .find(|folder| folder.join("index.json").is_file())
        .expect("assets/brushes above the engine's folder");
    let events = pack_stroke();
    let cases = files(&brushes, "myb");
    assert!(cases.len() >= 10);
    for path in cases {
        let name = path.file_stem().unwrap().to_string_lossy().to_string();
        let brush = myb::from_str(&std::fs::read_to_string(&path).unwrap()).unwrap();
        let (width, height, expected) = read_png(&here().join("tests/presets").join(format!("{name}.png")));
        let actual = render(&brush, width, height, &events);
        let difference = mean_difference(&actual, &expected);
        println!("{name:28} {difference:.4}");
        assert!(difference <= TOLERANCE, "{name}: {difference:.4}");
    }
}
