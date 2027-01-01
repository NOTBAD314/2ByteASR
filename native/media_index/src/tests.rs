use super::*;
use base64::Engine;
#[test]
fn exact_tail_and_corruption() -> Result<()> {
    let tmp = tempfile::tempdir()?;
    let mut db = Index::open(tmp.path(), 8)?;
    let id = "0".repeat(64);
    let pcm: Vec<_> = (0..49)
        .flat_map(|i| {
            if i == 48 {
                [-4800i16, -30]
            } else {
                [100i16, -20]
            }
        })
        .flat_map(i16::to_le_bytes)
        .collect();
    let build = json!({"op":"wave","track":4,"channels":2,"block":0,"id":id});
    db.run(&build, &pcm)?;
    let mut q = json!({"op":"view","track":4,"channel":0,"start":0,"end":2,"pixels":1,"id":id});
    let b = base64::engine::general_purpose::STANDARD
        .decode(db.run(&q, &[])?["bins"].as_str().unwrap())?;
    assert_eq!(&b[..4], &[64, 237, 100, 0]);
    assert!((f32::from_le_bytes(b[4..].try_into()?) - (23520000f32 / 49.).sqrt()).abs() < 0.01);
    q["channel"] = json!(1);
    let v = db.run(&q, &[])?;
    db.0.execute("UPDATE pages SET b=zeroblob(16) WHERE k='w/4/1/1'", [])?;
    assert!(db.run(&q, &[]).is_err());
    db.run(&build, &pcm)?;
    assert_eq!(v, db.run(&q, &[])?);
    q["pixels"] = json!(0);
    assert!(db.run(&q, &[]).is_err());
    Ok(())
}
#[test]
fn rollback_no_partial_marker() -> Result<()> {
    let tmp = tempfile::tempdir()?;
    let mut db = Index::open(tmp.path(), 8)?;
    db.0.execute_batch("CREATE TRIGGER fault BEFORE INSERT ON pages WHEN new.k='w/0/1/16' BEGIN SELECT RAISE(ABORT,'fault'); END;")?;
    assert!(
        db.run(
            &json!({"op":"wave","id":"a".repeat(64),"track":0,"channels":2,"block":0}),
            &[0; 96]
        )
        .is_err()
    );
    assert_eq!(
        db.0.query_row("SELECT count(*) FROM pages", [], |r| r.get::<_, i64>(0))?,
        0
    );
    Ok(())
}
#[test]
fn foreign_and_future_version() -> Result<()> {
    let tmp = tempfile::tempdir()?;
    let db = Index::open(tmp.path(), 8)?;
    db.0.execute_batch("PRAGMA user_version=7")?;
    drop(db);
    assert!(Index::open(tmp.path(), 8).is_err());
    let other = tempfile::tempdir()?;
    let file = other.path().join("tubai-media-v3.sqlite");
    std::fs::write(&file, b"project")?;
    assert!(Index::open(other.path(), 8).is_err());
    assert_eq!(std::fs::read(file)?, b"project");
    Ok(())
}
#[test]
fn keyframe_and_direction() -> Result<()> {
    let tmp = tempfile::tempdir()?;
    let mut db = Index::open(tmp.path(), 8)?;
    let id = "b".repeat(64);
    let q = json!({"op":"packets","stream":2,"pos":8192,"id":id});
    for (last, expected) in [(8280, false), (8320, true)] {
        let rows = json!([
            [8000, 8000000, true],
            [8200, 8200000, false],
            [8240, 8240000, false],
            [last, last * 1000, false]
        ]);
        assert_eq!(
            db.run(&q, &serde_json::to_vec(&rows)?)?["variable_ticks"],
            expected
        );
    }
    assert_eq!(
        db.run(
            &json!({"op":"prev","id":id,"key":"gop/2","pos":8200000}),
            &[]
        )?["pos"],
        8000000
    );
    let p = video::plan(&json!({"start":400,"end":800,"duration":1000,"slots":4,"backward":true}))?;
    assert_eq!(p["prefetch"], json!([320, 256]));
    Ok(())
}
#[test]
fn capacity_retries_without_dropping_active_source() -> Result<()> {
    let tmp = tempfile::tempdir()?;
    let mut db = Index::open(tmp.path(), 8)?;
    let payload = vec![5; 3 * 1024 * 1024];
    let mut q = json!({"op":"put","key":"thumb/0","id":"a".repeat(64),"pos":0});
    db.run(&q, &payload)?;
    q["id"] = json!("b".repeat(64));
    db.run(&q, &payload)?;
    q["pos"] = json!(1);
    db.run(&q, &payload)?;
    assert_eq!(
        db.0.query_row(
            "SELECT count(*) FROM pages WHERE id=?",
            ["b".repeat(64)],
            |r| r.get::<_, i64>(0)
        )?,
        2
    );
    assert_eq!(
        db.0.query_row("SELECT count(*) FROM pages", [], |r| r.get::<_, i64>(0))?,
        2
    );
    Ok(())
}

#[test]
fn compact_exact_all_levels_and_alias() -> Result<()> {
    let tmp = tempfile::tempdir()?;
    let mut db = Index::open(tmp.path(), 16)?;
    let id = "e".repeat(64);
    let data: Vec<i16> = (0..BLOCK * 48 - 17)
        .map(|i| match i {
            100 => i16::MIN,
            2048 => i16::MAX,
            _ => ((i * 47) % 62001) as i16,
        })
        .collect();
    for silence in [false, true] {
        let pcm: Vec<_> = data
            .iter()
            .flat_map(|&v| [v, v])
            .flat_map(|v| if silence { [0; 2] } else { v.to_le_bytes() })
            .collect();
        db.run(
            &json!({"op":"wave","id":id,"block":0,"track":0,"channels":2}),
            &pcm,
        )?;
        for exp in 0..14 {
            let step = 1 << exp;
            let q = json!({"op":"view","id":id,"track":0,"channel":1,"start":0,"end":BLOCK,"pixels":BLOCK/step});
            let bytes = base64::engine::general_purpose::STANDARD
                .decode(db.run(&q, &[])?["bins"].as_str().unwrap())?;
            assert_eq!(bytes.len(), 8 * BLOCK / step);
            for (v, b) in data.chunks(step * 48).zip(bytes.as_chunks::<8>().0) {
                if silence {
                    assert_eq!(*b, [0; 8]);
                    continue;
                }
                assert_eq!(&b[..2], v.iter().min().unwrap().to_le_bytes());
                assert_eq!(&b[2..4], v.iter().max().unwrap().to_le_bytes());
                let rms = (v.iter().map(|&x| (x as f64).powi(2)).sum::<f64>() / v.len() as f64)
                    .sqrt() as f32;
                assert_eq!(&b[4..], rms.to_le_bytes());
            }
        }
    }
    Ok(())
}
