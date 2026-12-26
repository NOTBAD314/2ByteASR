use crate::text;
use serde_json::Value;
use ss_core::GlossaryRows;
use ss_core::terms::{AliasRow, TermRow};
use std::path::Path;

/// `game_profiles.json`, a file of `lexicons/`, a folder with both, or rows in this engine's own form.
/// `games` keeps only these games; empty keeps all.
pub fn read_glossary(path: &Path, games: &[String]) -> Result<GlossaryRows, String> {
    let mut rows = GlossaryRows::default();
    add(path, games, &mut rows)?;
    Ok(rows)
}

fn add(path: &Path, games: &[String], rows: &mut GlossaryRows) -> Result<(), String> {
    if path.is_dir() {
        let mut files: Vec<_> = [path.join("game_profiles.json"), path.join("lexicons")].into_iter().filter(|p| p.exists()).collect();
        if files.is_empty() {
            files = std::fs::read_dir(path).map_err(|e| format!("{}: {e}", path.display()))?.flatten().map(|e| e.path())
                .filter(|p| p.extension().is_some_and(|e| e == "json")).collect();
            files.sort();
        }
        return files.iter().try_for_each(|f| add(f, games, rows));
    }
    let root: Value = serde_json::from_str(&text(path)?).map_err(|e| format!("{}: {e}", path.display()))?;
    let wanted = |game: &str| games.is_empty() || games.iter().any(|g| game.contains(g.as_str()));
    let string = |v: &Value| v.as_str().unwrap_or("").to_string();
    if let Some(profiles) = root["profiles"].as_object() {
        for (game, profile) in profiles.iter().filter(|(g, _)| wanted(g)) {
            for term in profile["terms"].as_array().into_iter().flatten() {
                let aliases = term["aliases"].as_array().into_iter().flatten().filter_map(Value::as_str).map(|a| AliasRow::Plain(a.into())).collect();
                rows.terms.push(TermRow { canonical: string(&term["canonical"]), aliases, category: string(&term["category"]), game: game.clone() });
            }
            for pair in profile["blocked_mappings"].as_array().into_iter().flatten() {
                rows.blocked.push((string(&pair[0]), string(&pair[1])));
            }
        }
    } else if let Some(entries) = root["entries"].as_array() {
        let game = string(&root["game"]);
        // Words of games in general belong to every game.
        if wanted(&game) || game.contains("通用") {
            rows.terms.extend(entries.iter().map(|e| TermRow {
                canonical: string(&e["name"]), aliases: Vec::new(), category: string(&root["category"]), game: game.clone(),
            }));
        }
    } else if root["terms"].is_array() {
        let own: GlossaryRows = serde_json::from_value(root).map_err(|e| format!("{}: {e}", path.display()))?;
        rows.terms.extend(own.terms);
        rows.blocked.extend(own.blocked);
    } else {
        return Err(format!("{}: not a glossary", path.display()));
    }
    Ok(())
}
