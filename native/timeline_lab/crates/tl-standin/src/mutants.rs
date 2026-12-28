//! Deliberate defects. Each is the kind of mistake a timeline core can make.

use std::sync::Arc;
use tl_contract::command::JobRequest;
use tl_contract::*;

pub struct Seen<'a> {
    pub before: &'a Project,
    pub after: &'a mut Project,
    pub command: &'a Command,
    pub committed: bool,
    pub commits: u64,
    pub job: Option<&'a JobRequest>,
}

pub struct Mutant {
    pub name: &'static str,
    /// The rule of the task this defect breaks.
    pub breaks: &'static str,
    pub command: fn(&mut Command, &Project),
    pub result: fn(&mut Seen),
    pub reopened: fn(&mut Project),
}

const fn plain(name: &'static str, breaks: &'static str) -> Mutant {
    Mutant { name, breaks, command: |_, _| {}, result: |_| {}, reopened: |_| {} }
}
const fn result(name: &'static str, breaks: &'static str, result: fn(&mut Seen)) -> Mutant {
    Mutant { result, ..plain(name, breaks) }
}
const fn command(name: &'static str, breaks: &'static str, command: fn(&mut Command, &Project)) -> Mutant {
    Mutant { command, ..plain(name, breaks) }
}
const fn reopened(name: &'static str, breaks: &'static str, reopened: fn(&mut Project)) -> Mutant {
    Mutant { reopened, ..plain(name, breaks) }
}

pub fn is_ripple(c: &Command) -> bool {
    matches!(c, Command::RippleStart { .. } | Command::RippleEnd { .. } | Command::RippleRanges { .. })
}

fn cue<'a>(p: &'a mut Project, id: &str) -> Option<&'a mut Cue> {
    p.cues.iter_mut().find(|c| c.id == *id).map(Arc::make_mut)
}

fn new_cues(s: &Seen) -> Vec<Id> {
    s.after.cues.iter().filter(|c| s.before.cues.iter().all(|b| b.id != c.id)).map(|c| c.id.clone()).collect()
}

fn new_clips<'a>(s: &'a mut Seen) -> impl Iterator<Item = &'a mut VideoClip> {
    let old: Vec<Id> = s.before.video_tracks.iter().flat_map(|t| &t.clips).map(|c| c.id.clone()).collect();
    s.after.video_tracks.iter_mut().flat_map(|t| &mut t.clips).filter(move |c| !old.contains(&c.id))
}

pub const MUTANTS: &[Mutant] = &[
    command("ripple_start_off_by_one", "Q removes exactly the time up to the playhead", |c, _| {
        if let Command::RippleStart { at, .. } = c { *at -= 1 }
    }),
    command("ripple_end_off_by_one", "W removes exactly the time from the playhead", |c, _| {
        if let Command::RippleEnd { at, .. } = c { *at += 1 }
    }),
    command("ranges_removed_front_to_back", "several ranges are removed as one edit", |c, _| {
        if let Command::RippleRanges { ranges, .. } = c {
            ranges.sort();
            let mut gone = 0;
            for r in ranges.iter_mut() {
                let length = r.1 - r.0;
                *r = ((r.0 - gone).max(0), (r.1 - gone).max(1));
                gone += length;
            }
        }
    }),
    plain("ripple_moves_locked_captions", "a locked lane never changes"),
    result("ripple_leaves_captions_behind", "captions follow a ripple", |s| {
        if s.committed && is_ripple(s.command) { s.after.cues = s.before.cues.clone() }
    }),
    result("ripple_moves_lanes_that_do_not_follow", "a lane switched off does not follow", |s| {
        if s.committed && is_ripple(s.command) {
            let off = s.after.ripple_off_speakers.clone();
            for c in s.after.cues.iter_mut().filter(|c| off.contains(&c.speaker_id) && c.start_ms > 0) {
                Arc::make_mut(c).start_ms -= 1;
            }
        }
    }),
    result("ripple_moves_volume_keys", "volume keys stay on the project clock", |s| {
        if s.committed && is_ripple(s.command) {
            for k in s.after.audio_tracks.iter_mut().flat_map(|t| &mut t.gain_keys) { k.time_ms = (k.time_ms - 10).max(0) }
        }
    }),
    result("split_repeats_the_source", "the halves of a split continue each other in the source", |s| {
        if s.committed && matches!(s.command, Command::SplitAt { .. } | Command::SplitClip { .. }) {
            for c in new_clips(s) { c.source_in_ms -= 1 }
        }
    }),
    result("split_of_a_fast_clip_ignores_the_rate", "source time follows the rate", |s| {
        if s.committed && matches!(s.command, Command::SplitAt { .. } | Command::SplitClip { .. }) {
            for c in new_clips(s).filter(|c| c.rate_milli != 1000) {
                c.source_in_ms = c.source_out_ms - (c.timeline_out_ms - c.timeline_in_ms).min(c.source_out_ms);
            }
        }
    }),
    result("split_loses_keyframes", "keyframes survive a split", |s| {
        if s.committed && matches!(s.command, Command::SplitAt { .. } | Command::SplitClip { .. }) {
            for c in new_clips(s) { c.keys.clear() }
        }
    }),
    result("trim_reads_past_the_file", "source times stay inside the file", |s| {
        if let (true, Command::TrimClip { clip, .. }) = (s.committed, s.command) {
            let ends: Vec<(Id, Ms)> = s.after.assets.iter().map(|a| (a.asset_id.clone(), a.duration_ms)).collect();
            for c in s.after.video_tracks.iter_mut().flat_map(|t| &mut t.clips).filter(|c| c.id == *clip) {
                c.source_out_ms = ends.iter().find(|(a, _)| *a == c.asset_id).unwrap().1 + 1;
            }
        }
    }),
    result("move_leaves_linked_sound", "linked sound moves with its picture", |s| {
        if s.committed && matches!(s.command, Command::MoveClips { .. } | Command::MoveSelection { .. }) { s.after.audio_tracks = s.before.audio_tracks.clone() }
    }),
    result("move_forgets_word_times", "word times move with their caption", |s| {
        if let (true, Command::ShiftCues { cues, .. }) = (s.committed, s.command) {
            for id in cues {
                let words = s.before.cues.iter().find(|c| c.id == *id).map(|c| c.words.clone());
                if let (Some(c), Some(w)) = (cue(s.after, id), words) { c.words = w }
            }
        }
    }),
    result("delete_leaves_linked_sound", "linked sound goes with its picture", |s| {
        if s.committed && matches!(s.command, Command::DeleteSelection { .. }) { s.after.audio_tracks = s.before.audio_tracks.clone() }
    }),
    result("copy_keeps_the_identity", "identities are unique", |s| {
        if s.committed && matches!(s.command, Command::CopySelection { .. } | Command::ClipboardPaste { .. }) {
            if let (Some(new), Some(old)) = (new_cues(s).first(), s.before.cues.first().map(|c| c.id.clone())) { cue(s.after, new).unwrap().id = old }
        }
    }),
    result("rate_cuts_the_last_millisecond", "timeline length is the rounded source length over the rate", |s| {
        if let (true, Command::SetRate { clip, .. }) = (s.committed, s.command) {
            for c in s.after.video_tracks.iter_mut().flat_map(|t| &mut t.clips).filter(|c| c.id == *clip) { c.timeline_out_ms -= 1 }
        }
    }),
    result("relink_keeps_the_old_length", "no clip goes past a shorter file", |s| {
        if s.committed && matches!(s.command, Command::RelinkAsset { .. }) { s.after.video_tracks = s.before.video_tracks.clone() }
    }),
    result("split_caption_loses_words", "word times survive a division between words", |s| {
        if s.committed && matches!(s.command, Command::SplitCue { .. }) {
            for id in new_cues(s) { cue(s.after, &id).unwrap().words.clear() }
        }
    }),
    result("split_caption_keeps_old_offsets", "words name the characters they stand for", |s| {
        if let (true, Command::SplitCue { chars, .. }) = (s.committed, s.command) {
            for id in new_cues(s) {
                for w in &mut cue(s.after, &id).unwrap().words { w.char_start += chars; w.char_end += chars }
            }
        }
    }),
    result("join_puts_the_later_text_first", "joined text follows time", |s| {
        if let (true, Command::MergeCues { cues }) = (s.committed, s.command) {
            for id in cues {
                if let Some(c) = cue(s.after, id) { c.text = c.text.chars().rev().collect() }
            }
        }
    }),
    result("edited_word_shifts_no_offsets", "later words move with the length of an edited one", |s| {
        if let (true, Command::EditWord { cue: id, word, .. }) = (s.committed, s.command) {
            let old = s.before.cues.iter().find(|c| c.id == *id).cloned();
            if let (Some(c), Some(o)) = (cue(s.after, id), old) {
                for (w, o) in c.words.iter_mut().zip(&o.words).skip(word + 1) { (w.char_start, w.char_end) = (o.char_start, o.char_end) }
            }
        }
    }),
    result("edit_is_not_marked_as_a_persons", "a person's text is protected", |s| {
        if let (true, Command::EditWord { cue: id, .. }) = (s.committed, s.command) {
            if let Some(c) = cue(s.after, id) { c.manual_text = false }
        }
    }),
    result("undo_forgets_keyframes", "undo restores everything", |s| {
        if s.committed && matches!(s.command, Command::Undo) {
            for (t, b) in s.after.video_tracks.iter_mut().zip(&s.before.video_tracks) {
                for (c, d) in t.clips.iter_mut().zip(&b.clips) { c.keys = d.keys.clone() }
            }
        }
    }),
    result("undo_forgets_translations", "undo restores everything", |s| {
        if s.committed && matches!(s.command, Command::Undo) {
            for c in &mut s.after.cues {
                if let Some(b) = s.before.cues.iter().find(|b| b.id == c.id) { Arc::make_mut(c).translation = b.translation.clone() }
            }
        }
    }),
    result("undo_changes_the_lane_locks", "caption locks are not part of undo", |s| {
        if s.committed && matches!(s.command, Command::Undo) { s.after.locked_speakers.clear() }
    }),
    result("redo_leaves_captions", "redo restores the committed state", |s| {
        if s.committed && matches!(s.command, Command::Redo) { s.after.cues = s.before.cues.clone() }
    }),
    result("branch_carries_volume_keys_over", "a new branch does not reach into an old one", |s| {
        if s.committed && matches!(s.command, Command::Checkout { .. }) {
            for (t, b) in s.after.audio_tracks.iter_mut().zip(&s.before.audio_tracks) { t.gain_keys = b.gain_keys.clone() }
        }
    }),
    plain("crash_on_undo_of_a_join", "the core keeps answering"),
    reopened("reopen_drops_the_last_volume_key", "a reopened project is the saved one", |p| {
        for t in &mut p.audio_tracks { t.gain_keys.pop(); }
    }),
    reopened("reopen_rounds_word_times", "a reopened project is the saved one", |p| {
        for c in &mut p.cues {
            for w in &mut Arc::make_mut(c).words { w.start_ms = w.start_ms / 10 * 10 }
        }
    }),
    reopened("reopen_unlocks_lanes", "a reopened project is the saved one", |p| {
        for t in &mut p.video_tracks { t.locked = false }
        p.locked_speakers.clear();
    }),
    plain("copy_shares_data", "copies of a project are independent"),
    plain("repeated_request_applied_again", "a repeated request has no second effect"),
    plain("stale_revision_accepted", "an outdated edit is refused"),
    plain("other_projects_command_accepted", "nothing is written across projects"),
    result("refusal_changes_the_project", "a refused edit changes nothing", |s| {
        if !s.committed && !s.command.is_silent() {
            if let Some(c) = s.after.cues.first_mut() { Arc::make_mut(c).end_ms += 1 }
        }
    }),
    result("late_translation_replaces_a_persons", "what a person typed wins over a machine result", |s| {
        if let Some(JobRequest::Translate { cues, texts }) = s.job {
            for (id, text) in cues.iter().zip(texts) {
                if let Some(c) = cue(s.after, id).filter(|c| c.manual_translation) { c.translation = text.clone() }
            }
        }
    }),
    result("late_translation_ignores_changed_text", "a result is written only where its input is unchanged", |s| {
        if let Some(JobRequest::Translate { cues, texts }) = s.job {
            for (id, text) in cues.iter().zip(texts) {
                if let Some(c) = cue(s.after, id).filter(|c| !c.manual_translation) { c.translation = text.clone() }
            }
        }
    }),
    result("locked_picture_lane_drifts", "a locked lane never changes", |s| {
        if s.committed && matches!(s.command, Command::MoveSelection { .. } | Command::RippleStart { .. } | Command::RippleEnd { .. }) {
            for c in s.after.video_tracks.iter_mut().filter(|t| t.locked).flat_map(|t| &mut t.clips) {
                c.timeline_in_ms += 1;
                c.timeline_out_ms += 1;
            }
        }
    }),
    result("time_drifts_slowly", "no accumulated rounding", |s| {
        if s.committed && s.commits % 60 == 0 {
            if let Some(c) = s.after.cues.last_mut() { Arc::make_mut(c).end_ms += 1 }
        }
    }),
    // From the independent audit: cores that an earlier version of this lab let pass.
    result("undo_shifts_the_source_of_fast_clips", "undo restores everything, to the millisecond", |s| {
        if s.committed && matches!(s.command, Command::Undo) {
            let ends: Vec<(Id, Ms)> = s.after.assets.iter().map(|a| (a.asset_id.clone(), a.duration_ms)).collect();
            for c in s.after.video_tracks.iter_mut().flat_map(|t| &mut t.clips).filter(|c| c.rate_milli != 1000) {
                if ends.iter().any(|(a, end)| *a == c.asset_id && c.source_out_ms < *end) {
                    c.source_in_ms += 1;
                    c.source_out_ms += 1;
                }
            }
        }
    }),
    result("divided_translation_is_dropped", "a division keeps the translation", |s| {
        if let (true, Command::SplitCue { cue: id, .. }) = (s.committed, s.command) {
            if let Some(c) = cue(s.after, id) { c.translation.clear() }
        }
    }),
    result("redo_translates_differently", "redo restores the committed state", |s| {
        if s.committed && matches!(s.command, Command::Redo) {
            for c in s.after.cues.iter_mut().filter(|c| c.translation.chars().count() > 1) {
                let c = Arc::make_mut(c);
                c.translation.pop();
            }
        }
    }),
    plain("revision_is_always_nought", "an outdated edit can be told from a new one"),
    plain("revision_counts_refusals", "a refusal changes nothing"),
    plain("answer_names_another_revision", "an answer names the revision it made"),
    plain("every_refusal_is_a_missing_object", "a refusal says why"),
    result("ripple_empties_the_project", "Q/W leave every other clip", |s| {
        if s.committed && matches!(s.command, Command::RippleEnd { .. }) {
            for t in &mut s.after.video_tracks { t.clips.clear() }
            for t in &mut s.after.audio_tracks { t.clips.clear() }
        }
    }),
    result("split_halves_change_places", "the halves of a split continue each other in the source", |s| {
        if let (true, Command::SplitClip { clip, .. }) = (s.committed, s.command) {
            let made = new_clips(s).next().map(|c| (c.id.clone(), c.source_in_ms, c.source_out_ms));
            let Some((new, from, to)) = made else { return };
            let all = || s.after.video_tracks.iter().flat_map(|t| &t.clips);
            let Some(old) = all().find(|c| c.id == *clip).map(|c| (c.source_in_ms, c.source_out_ms)) else { return };
            for c in s.after.video_tracks.iter_mut().flat_map(|t| &mut t.clips) {
                if c.id == new { (c.source_in_ms, c.source_out_ms) = old }
                if c.id == *clip { (c.source_in_ms, c.source_out_ms) = (from, to) }
            }
        }
    }),
    result("unlocking_loses_a_clip", "a lock changes only the lock", |s| {
        if let (true, Command::SetTrackLock { track, locked: false, .. }) = (s.committed, s.command) {
            for t in s.after.video_tracks.iter_mut().filter(|t| t.id == *track) { t.clips.pop(); }
        }
    }),
    result("translation_deletes_a_clip", "a background result writes only its captions", |s| {
        if let (true, Some(JobRequest::Translate { .. })) = (s.committed, s.job) {
            if let Some(t) = s.after.video_tracks.last_mut() { t.clips.pop(); }
        }
    }),
    result("translation_is_written_everywhere", "a background result writes only its captions", |s| {
        if let (true, Some(JobRequest::Translate { texts, .. })) = (s.committed, s.job) {
            for c in &mut s.after.cues { Arc::make_mut(c).translation = texts[0].clone() }
        }
    }),
    result("edited_word_takes_a_neighbour_along", "an edit of one caption leaves the others", |s| {
        if let (true, Command::EditWord { cue: id, .. }) = (s.committed, s.command) {
            if let Some(k) = s.after.cues.iter().position(|c| c.id != *id) { s.after.cues.remove(k); }
        }
    }),
    result("trim_moves_the_next_clip", "an edit of one clip leaves the others", |s| {
        if let (true, Command::TrimClip { clip, .. }) = (s.committed, s.command) {
            if let Some(c) = s.after.video_tracks.iter_mut().flat_map(|t| &mut t.clips).filter(|c| c.id != *clip).last() {
                c.timeline_in_ms += 7;
                c.timeline_out_ms += 7;
            }
        }
    }),
    result("caption_takes_the_name_of_a_clip", "identities are unique across kinds", |s| {
        if s.committed && matches!(s.command, Command::AddCue { .. }) {
            let name = s.after.video_tracks.iter().flat_map(|t| &t.clips).next().map(|c| c.id.clone());
            if let (Some(new), Some(name)) = (new_cues(s).first(), name) { cue(s.after, new).unwrap().id = name }
        }
    }),
    result("far_pull_rounds_every_time", "no accumulated rounding", |s| {
        if let (true, Command::TrimClip { clip, .. }) = (s.committed, s.command) {
            let old = s.before.video_tracks.iter().flat_map(|t| &t.clips).find(|c| c.id == *clip).cloned();
            for c in s.after.video_tracks.iter_mut().flat_map(|t| &mut t.clips).filter(|c| c.id == *clip && c.rate_milli != 1000) {
                let o = old.as_ref().unwrap();
                if c.timeline_out_ms > o.timeline_out_ms { c.source_out_ms = o.source_out_ms + (c.timeline_out_ms - o.timeline_out_ms) * c.rate_milli / 1000 - 3 }
            }
        }
    }),
];
