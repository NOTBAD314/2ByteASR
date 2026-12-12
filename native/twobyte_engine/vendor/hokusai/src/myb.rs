//! `.myb` JSON read/write — fully compatible with libmypaint v3 brush files.
//!
//! libmypaint's on-disk format is documented in `brushlib/brushsettings.json`
//! and `brushlib/mypaint-brush.c`. Top-level shape:
//!
//! ```json
//! {
//!   "version": 3,
//!   "group": "...",
//!   "parent_brush_name": "...",
//!   "comment": "...",
//!   "settings": {
//!     "<setting_name>": {
//!       "base_value": 1.0,
//!       "inputs": {
//!         "<input_name>": [[x0, y0], [x1, y1], ...]
//!       }
//!     }
//!   }
//! }
//! ```
//!
//! 2ByteASR only reads brushes; upstream's writer and its error crate are left out. Unknown settings
//! and inputs are kept by name so a caller can say what a brush asks for that is not painted.

use std::collections::BTreeMap;

use crate::brush::UnknownSetting;
use crate::{Brush, BrushInput, BrushSetting, InputMapping, SettingValue};
use serde::Deserialize;

/// libmypaint's `brushsettings.json` defaults for every setting whose
/// `def` is non-zero, plus the special `opaque_multiply` pressure
/// mapping that `mypaint_brush_set_defaults` installs. Settings absent
/// from the .myb JSON inherit these values, matching libmypaint's
/// behaviour where `mypaint_brush_new` seeds the brush with the JSON
/// defaults before any per-brush override.
fn apply_libmypaint_defaults(brush: &mut Brush) {
    use BrushSetting::*;
    const DEFAULTS: &[(BrushSetting, f32)] = &[
        (Opaque, 1.0),
        (OpaqueLinearize, 0.9),
        (Radius, 2.0),
        (Hardness, 0.8),
        (AntiAliasing, 1.0),
        (DabsPerActualRadius, 2.0),
        (Speed1Slowness, 0.04),
        (Speed2Slowness, 0.8),
        (Speed1Gamma, 4.0),
        (Speed2Gamma, 4.0),
        (OffsetBySpeedSlowness, 1.0),
        (SmudgeLength, 0.5),
        (StrokeDurationLogarithmic, 4.0),
        (EllipticalDabRatio, 1.0),
        (EllipticalDabAngle, 90.0),
        (DirectionFilter, 2.0),
        (GridmapScaleX, 1.0),
        (GridmapScaleY, 1.0),
        (PosterizeNum, 0.05),
        // libmypaint v1.6.1's compiled default for PAINT_MODE is 0.0,
        // NOT the 1.0 the current master brushsettings.json shows
        // (the JSON was bumped post-v1.6.1 but our reference dylib
        // uses the older C-side `setting_info()->def` of 0.0). Tracing
        // an imp_details stroke through libmypaint shows paint=0.00
        // on every dab — proof the runtime default is 0, not 1.
        (Paint, 0.0),
    ];
    for (setting, def) in DEFAULTS {
        if brush.get(*setting).base_value == 0.0
            && brush.get(*setting).inputs.is_empty()
            && brush.get(*setting).unknown_inputs.is_empty()
        {
            brush.set(*setting, SettingValue::constant(*def));
        }
    }
    // opaque_multiply default: base 0 with pressure mapping [(0,0),(1,1)].
    // We only install it when the brush left the setting completely
    // untouched — a brush that explicitly clears it should stay cleared.
    let om = brush.get(OpaqueMultiply);
    if om.base_value == 0.0 && om.inputs.is_empty() && om.unknown_inputs.is_empty() {
        let mut sv = SettingValue::constant(0.0);
        sv.inputs.push(InputMapping {
            input: BrushInput::Pressure,
            points: vec![(0.0, 0.0), (1.0, 1.0)],
        });
        brush.set(OpaqueMultiply, sv);
    }
}

#[derive(Debug, Deserialize)]
struct Raw {
    #[serde(default = "default_version")]
    version: u32,
    #[serde(default)]
    group: Option<String>,
    #[serde(default)]
    parent_brush_name: Option<String>,
    #[serde(default)]
    comment: Option<String>,
    #[serde(default)]
    settings: BTreeMap<String, RawSetting>,
}

fn default_version() -> u32 {
    3
}

#[derive(Debug, Deserialize)]
struct RawSetting {
    #[serde(default)]
    base_value: f32,
    #[serde(default)]
    inputs: BTreeMap<String, Vec<[f32; 2]>>,
}

/// Parse a `.myb` JSON document into a [`Brush`].
pub fn from_str(json: &str) -> Result<Brush, serde_json::Error> {
    let raw: Raw = serde_json::from_str(json)?;
    let mut brush = Brush::new();
    brush.version = raw.version;
    brush.group = raw.group;
    brush.parent_brush_name = raw.parent_brush_name;
    brush.comment = raw.comment;

    // libmypaint initialises every setting to its `brushsettings.json`
    // default before applying overrides from the .myb file
    // (mypaint_brush_new → set_defaults in mypaint-brush.c). Many
    // commonly-omitted settings have non-zero defaults — most
    // visibly `paint_mode = 1.0` (spectral pigment mixing) and
    // `opaque_multiply = 0` with a pressure curve [(0,0),(1,1)] —
    // so brushes that don't list them in JSON still pick up the
    // libmypaint behaviour. Apply the same defaults here.
    apply_libmypaint_defaults(&mut brush);

    for (name, rs) in raw.settings {
        let Some(setting) = BrushSetting::from_cname(&name) else {
            // Unknown setting — preserve for lossless round-trip.
            let mut u = UnknownSetting {
                base_value: rs.base_value,
                inputs: BTreeMap::new(),
            };
            for (iname, points) in rs.inputs {
                u.inputs
                    .insert(iname, points.into_iter().map(|p| (p[0], p[1])).collect());
            }
            brush.unknown_settings.insert(name, u);
            continue;
        };

        let mut sv = SettingValue {
            base_value: rs.base_value,
            inputs: Vec::with_capacity(rs.inputs.len()),
            unknown_inputs: BTreeMap::new(),
        };
        for (iname, points) in rs.inputs {
            let Some(input) = BrushInput::from_cname(&iname) else {
                // Stash inputs hokusai doesn't recognise so the
                // `to_string_pretty` path can put them back. They don't
                // participate in evaluation — newer brush packs that ship
                // exotic inputs will lose dynamics until those inputs are
                // implemented, but the JSON survives a round trip.
                sv.unknown_inputs
                    .insert(iname, points.into_iter().map(|p| (p[0], p[1])).collect());
                continue;
            };
            sv.inputs.push(InputMapping {
                input,
                points: points.into_iter().map(|p| (p[0], p[1])).collect(),
            });
        }
        brush.set(setting, sv);
    }

    Ok(brush)
}

#[cfg(test)]
mod tests {
    use super::*;

    const SAMPLE: &str = r#"{
        "version": 3,
        "comment": "test",
        "settings": {
            "opaque": { "base_value": 1.0, "inputs": { "pressure": [[0.0, 0.0], [1.0, 1.0]] } },
            "radius_logarithmic": { "base_value": 2.5 }
        }
    }"#;

    #[test]
    fn parses_basic() {
        let b = from_str(SAMPLE).unwrap();
        assert_eq!(b.version, 3);
        assert_eq!(b.comment.as_deref(), Some("test"));
        assert_eq!(b.get(BrushSetting::Opaque).base_value, 1.0);
        assert_eq!(b.get(BrushSetting::Radius).base_value, 2.5);
        assert_eq!(b.get(BrushSetting::Opaque).inputs.len(), 1);
        assert_eq!(
            b.get(BrushSetting::Opaque).inputs[0].input,
            BrushInput::Pressure
        );
    }
}
