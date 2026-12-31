//! Borrow the input only for one call. Never retain a Python handle, open
//! a file, invoke Qt, or allocate an object per history path / word.
use serde_core::de::{DeserializeSeed, Deserializer, Error, IgnoredAny, MapAccess, Visitor};
use serde_json::value::RawValue;
use std::{collections::HashSet, fmt, panic::catch_unwind, slice};

const ABI: u32 = 0x0001_0001;
const MAX_NODES: usize = 65_536;
const MAX_PARTS: usize = 4096;
const MIN_BYTES: usize = 32 * 1024;

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct Span {
    key: usize,
    size: usize,
    start: usize,
    stop: usize,
}

// The ordinary reader must reject hostile inputs on open, not later on
// undo. RawValue validates syntax, but intentionally ignores the CPython
// decoder's recursion and integer-conversion budgets. Fall back well before
// those limits. Strings can contain arbitrary brackets and long numbers.
fn compatible_array(raw: &[u8]) -> bool {
    let mut depth = 0_i32;
    let mut digits = 0;
    let mut string = false;
    let mut escaped = false;
    for &ch in raw {
        if string {
            if escaped {
                escaped = false;
            } else if ch == b'\\' {
                escaped = true;
            } else if ch == b'"' {
                string = false;
            } else if ch < 0x20 {
                return false;
            }
            continue;
        }
        if ch.is_ascii_digit() {
            digits += 1;
            if digits > 640 { return false; }
            continue;
        }
        digits = 0;
        match ch {
            b'"' => string = true,
            b'[' | b'{' => {
                depth += 1;
                if depth > 256 { return false; }
            }
            b']' | b'}' => depth -= 1,
            _ => (),
        }
    }
    !string && depth == 0
}

struct Scan<'a> {
    input: &'a str,
    spans: Vec<Span>,
}

#[derive(Clone, Copy)]
enum Scope<'a> {
    Project,
    State,
    Graph,
    Nodes,
    Node(&'a str),
}

struct Map<'a, 'de> {
    scan: &'a mut Scan<'de>,
    scope: Scope<'de>,
}

impl<'de> DeserializeSeed<'de> for Map<'_, 'de> {
    type Value = ();
    fn deserialize<D: Deserializer<'de>>(self, d: D) -> Result<(), D::Error> {
        d.deserialize_map(self)
    }
}

impl<'de> Visitor<'de> for Map<'_, 'de> {
    type Value = ();
    fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("a project or journal object")
    }
    fn visit_map<A: MapAccess<'de>>(self, mut a: A) -> Result<(), A::Error> {
        let mut keys = HashSet::new();
        while let Some(k) = a.next_key::<&'de str>()? {
            if keys.len() >= MAX_NODES || !keys.insert(k) {
                return Err(A::Error::custom("ambiguous project object"));
            }
            let child = match (self.scope, k) {
                (Scope::Project, "studio_state") => Scope::State,
                (Scope::State, "editor_branch_journal_v1") => Scope::Graph,
                (Scope::Graph, "nodes") => Scope::Nodes,
                (Scope::Nodes, id) if !id.is_empty() && id.len() <= 512 => Scope::Node(id),
                (Scope::Nodes, _) => return Err(A::Error::custom("invalid node id")),
                (Scope::Node(id), "delta") => {
                    let raw = a.next_value::<&'de RawValue>()?.get();
                    if !raw.starts_with('[') {
                        return Err(A::Error::custom("delta is not an array"));
                    }
                    if raw.len() >= MIN_BYTES {
                        if !compatible_array(raw.as_bytes()) {
                            return Err(A::Error::custom("use the ordinary JSON reader"));
                        }
                        if self.scan.spans.len() >= MAX_PARTS {
                            return Err(A::Error::custom("too many large journal entries"));
                        }
                        let base = self.scan.input.as_ptr() as usize;
                        let key = id.as_ptr() as usize - base;
                        let start = raw.as_ptr() as usize - base;
                        self.scan.spans.push(Span { key, size: id.len(), start, stop: start + raw.len() });
                    }
                    continue;
                }
                _ => {
                    a.next_value::<IgnoredAny>()?;
                    continue;
                }
            };
            a.next_value_seed(Map { scan: self.scan, scope: child })?;
        }
        Ok(())
    }
}

fn scan(bytes: &[u8]) -> Result<Vec<Span>, ()> {
    let input = std::str::from_utf8(bytes).map_err(|_| ())?;
    let mut result = Scan { input, spans: Vec::new() };
    let mut decoder = serde_json::Deserializer::from_str(input);
    Map { scan: &mut result, scope: Scope::Project }.deserialize(&mut decoder).map_err(|_| ())?;
    decoder.end().map_err(|_| ())?;
    Ok(result.spans)
}

#[unsafe(no_mangle)]
pub extern "C" fn tubai_journal_abi() -> u32 {
    if cfg!(debug_assertions) { 0 } else { ABI }
}

/// # Safety
/// Caller holds an immutable input for the entire call and a disjoint, aligned
/// output buffer for capacity Spans. Only POD offsets cross the boundary.
/// No writes on errors. A negative return always means use the ordinary reader.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tubai_journal_scan(
    data: *const u8, len: usize, out: *mut Span, capacity: usize,
) -> i32 {
    if data.is_null() || len == 0 || len > isize::MAX as usize || out.is_null()
        || !out.is_aligned() || capacity > MAX_PARTS {
        return -1;
    }
    catch_unwind(|| {
        // SAFETY: immutable Python bytes pinned for the call by ctypes.
        let input = unsafe { slice::from_raw_parts(data, len) };
        match scan(input) {
            Ok(rows) if rows.len() <= capacity => {
                // SAFETY: capacity was checked, the two allocations are disjoint.
                unsafe { std::ptr::copy_nonoverlapping(rows.as_ptr(), out, rows.len()) };
                rows.len() as i32
            }
            Ok(_) => -2,
            Err(()) => -3,
        }
    }).unwrap_or(-4)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_bad_input_and_duplicates() {
        for bytes in [b"{".as_slice(), b"{\"studio_state\":{},\"studio_state\":{}}", b"{}\n{}", &[0xff]] {
            assert!(scan(bytes).is_err());
        }
        assert!(scan(b"{\"a\": [1,2,\"delta\"]}").unwrap().is_empty());
    }

    #[test]
    fn reports_only_the_requested_array() {
        let arr = format!("[\"{}\"]", "词".repeat(12_000));
        let text = r#"{"studio_state":{"editor_branch_journal_v1":{"nodes":{"项目":{"delta":ARRAY}}}},"other":ARRAY}"#
            .replace("ARRAY", &arr);
        let spans = scan(text.as_bytes()).unwrap();
        assert_eq!(spans.len(), 1);
        let s = spans[0];
        assert_eq!(&text[s.key..s.key+s.size], "项目");
        assert_eq!(&text[s.start..s.stop], arr);
        let mut slot=Span {key:0,size:0,start:0,stop:0};
        unsafe {
            assert_eq!(tubai_journal_scan(text.as_ptr(),text.len(),&mut slot,0), -2);
            assert_eq!(tubai_journal_scan(std::ptr::null(),1,&mut slot,1), -1);
        }
        assert_eq!(slot.stop,0);
    }
}
