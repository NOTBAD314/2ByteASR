//! A track-local AVL interval tree. Half-open range queries may start inside
//! arbitrarily long clips. A single edit repairs just the two search paths.
use std::cmp::Ordering;
use std::collections::{BTreeSet, HashMap};
use std::sync::Arc;

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Span {
    pub start: i64,
    pub end: i64,
    pub id: Arc<str>,
    pub translated: bool,
}

type Link = Option<Box<Node>>;

struct Node {
    span: Span,
    left: Link,
    right: Link,
    height: i32,
    min_start: i64,
    max_end: i64,
    translations: usize,
    count: usize,
}

fn height(node: &Link) -> i32 {
    node.as_ref().map_or(0, |n| n.height)
}

impl Node {
    fn new(span: Span) -> Box<Self> {
        Box::new(Self {
            min_start: span.start,
            max_end: span.end,
            translations: span.translated as usize,
            count: 1,
            span,
            left: None,
            right: None,
            height: 1,
        })
    }

    fn update(&mut self) {
        self.height = 1 + height(&self.left).max(height(&self.right));
        self.min_start = self.left.as_ref().map_or(self.span.start, |l| l.min_start);
        self.max_end = self.span.end;
        self.translations = self.span.translated as usize;
        self.count = 1;
        for child in [&self.left, &self.right].into_iter().flatten() {
            self.max_end = self.max_end.max(child.max_end);
            self.translations += child.translations;
            self.count += child.count;
        }
    }

    fn rotate(mut self: Box<Self>, left: bool) -> Box<Self> {
        let mut head = if left {
            let mut new_head = self.right.take().unwrap();
            self.right = new_head.left.take();
            self.update();
            new_head.left = Some(self);
            new_head
        } else {
            let mut new_head = self.left.take().unwrap();
            self.left = new_head.right.take();
            self.update();
            new_head.right = Some(self);
            new_head
        };
        head.update();
        head
    }

    fn balance(mut self: Box<Self>) -> Box<Self> {
        self.update();
        let skew = height(&self.left) - height(&self.right);
        if skew > 1 {
            let child = self.left.take().unwrap();
            self.left = Some(if height(&child.right) > height(&child.left) {
                child.rotate(true)
            } else {
                child
            });
            self.rotate(false)
        } else if skew < -1 {
            let child = self.right.take().unwrap();
            self.right = Some(if height(&child.left) > height(&child.right) {
                child.rotate(false)
            } else {
                child
            });
            self.rotate(true)
        } else {
            self
        }
    }

    fn insert(link: Link, span: Span) -> Box<Self> {
        let Some(mut node) = link else {
            return Self::new(span);
        };
        let side = if span < node.span {
            &mut node.left
        } else {
            &mut node.right
        };
        *side = Some(Self::insert(side.take(), span));
        node.balance()
    }

    fn remove(link: Link, span: &Span) -> Link {
        let mut node = link?;
        match span.cmp(&node.span) {
            Ordering::Less => node.left = Self::remove(node.left, span),
            Ordering::Greater => node.right = Self::remove(node.right, span),
            Ordering::Equal => {
                if node.left.is_none() {
                    return node.right;
                }
                let Some(mut next) = node.right.as_deref() else {
                    return node.left;
                };
                while let Some(smaller) = next.left.as_deref() {
                    next = smaller;
                }
                node.span = next.span.clone();
                node.right = Self::remove(node.right, &node.span);
            }
        }
        Some(node.balance())
    }

    fn count_box(&self, bounds: &BoxBounds) -> usize {
        if self.min_start >= bounds.right
            || self.max_end <= bounds.viewport
            || (self.max_end <= bounds.left && self.max_end <= bounds.one_pixel)
        {
            return 0;
        }
        if self.min_start >= bounds.left && self.max_end <= bounds.right {
            return self.count;
        }
        bounds.contains(&self.span) as usize
            + self.left.as_ref().map_or(0, |n| n.count_box(bounds))
            + self.right.as_ref().map_or(0, |n| n.count_box(bounds))
    }

    fn visit<'a>(&'a self, query: &Query, visit: &mut impl FnMut(Hit<'a>)) {
        if self.max_end <= query.start
            || self.min_start >= query.end
            || (query.translation && self.translations == 0)
        {
            return;
        }
        // Only coalesce *fully contained* subpixel subtrees. Selection, picking
        // and editing always use exact intervals, including in a 6 h overview.
        if query.pixel_ms > 0
            && self.min_start >= query.start
            && self.max_end <= query.end
            && self.max_end - self.min_start <= query.pixel_ms
            && (!query.translation || self.translations == self.count)
        {
            visit(Hit::Pixel(self.min_start, self.max_end));
            return;
        }
        if let Some(left) = &self.left {
            left.visit(query, visit);
        }
        if self.span.start < query.end
            && self.span.end > query.start
            && (!query.translation || self.span.translated)
        {
            visit(Hit::Block(&self.span));
        }
        if let Some(right) = &self.right {
            right.visit(query, visit);
        }
    }
}

#[derive(Clone, Copy)]
pub struct Query {
    pub start: i64,
    pub end: i64,
    pub translation: bool,
    pub pixel_ms: i64,
}

impl Query {
    pub fn exact(start: i64, end: i64) -> Self {
        Self {
            start,
            end,
            translation: false,
            pixel_ms: 0,
        }
    }
}

pub enum Hit<'a> {
    Block(&'a Span),
    Pixel(i64, i64),
}

/// Time boundaries for the half-open marquee and Studio's minimum one
/// logical pixel width. Never bring a card from outside the viewport back.
pub struct BoxBounds {
    pub viewport: i64,
    pub left: i64,
    pub right: i64,
    pub one_pixel: i64,
}
impl BoxBounds {
    pub fn contains(&self, s: &Span) -> bool {
        s.end > self.viewport
            && s.start < self.right
            && (s.end > self.left || s.start > self.one_pixel)
    }
}

#[derive(Default)]
pub struct Index {
    root: Link,
    by_id: HashMap<Arc<str>, Span>,
    edges: BTreeSet<(i64, Arc<str>, bool)>,
}

impl Index {
    pub fn count_box(&self, bounds: &BoxBounds) -> usize {
        self.root.as_ref().map_or(0, |n| n.count_box(bounds))
    }

    /// At most one time in each direction, preserving ties for Qt's
    /// chronological priority. The caller can fall back if both violate a lock.
    pub fn nearest(&self, value: i64, radius: i64, skip: &[String]) -> Vec<String> {
        let mut ids = Vec::new();
        let center = (value, Arc::from(""), false);
        let eligible = |e: &&(i64, Arc<str>, bool)| !skip.iter().any(|k| k == e.1.as_ref());
        let left = self
            .edges
            .range(..center.clone())
            .rev()
            .take_while(|e| e.0 >= value.saturating_sub(radius))
            .find(eligible);
        let right = self
            .edges
            .range(center..)
            .take_while(|e| e.0 <= value.saturating_add(radius))
            .find(eligible);
        for hit in [left, right].into_iter().flatten() {
            for (_, id, _) in self.edges(hit.0, hit.0).filter(eligible) {
                ids.push(id.to_string());
            }
        }
        ids
    }

    pub fn len(&self) -> usize {
        self.by_id.len()
    }

    pub fn get(&self, id: &str) -> Option<&Span> {
        self.by_id.get(id)
    }

    pub fn remove(&mut self, id: &str) -> bool {
        let Some(span) = self.by_id.remove(id) else {
            return false;
        };
        self.root = Node::remove(self.root.take(), &span);
        self.edges.remove(&(span.start, span.id.clone(), false));
        self.edges.remove(&(span.end, span.id, true));
        true
    }

    pub fn put(&mut self, span: Span) {
        self.remove(&span.id);
        self.edges.insert((span.start, span.id.clone(), false));
        self.edges.insert((span.end, span.id.clone(), true));
        self.by_id.insert(span.id.clone(), span.clone());
        self.root = Some(Node::insert(self.root.take(), span));
    }

    pub fn visit<'a>(&'a self, query: Query, mut visit: impl FnMut(Hit<'a>)) {
        if query.end > query.start
            && let Some(root) = &self.root
        {
            root.visit(&query, &mut visit);
        }
    }

    pub fn window<'a>(&'a self, start: i64, end: i64, mut visit: impl FnMut(&'a Span)) {
        self.visit(Query::exact(start, end), |hit| {
            if let Hit::Block(span) = hit {
                visit(span);
            }
        });
    }

    pub fn edges(&self, start: i64, end: i64) -> impl Iterator<Item = &(i64, Arc<str>, bool)> {
        self.edges
            .range((start, Arc::from(""), false)..)
            .take_while(move |e| e.0 <= end)
    }

    /// Grip distance, active cue, then the same chronological ordering as Qt.
    /// A grip takes precedence over a body. Positions here are logical ms.
    pub fn pick(
        &self,
        pos: f64,
        radius: f64,
        active: &str,
        view: (i64, i64),
    ) -> Option<(&str, &'static str)> {
        let mut best = None;
        let mut score = (f64::INFINITY, true);
        let start = ((pos - radius.max(0.)).floor() as i64)
            .saturating_sub(1)
            .max(view.0);
        let end = ((pos + radius.max(0.)).ceil() as i64)
            .saturating_add(1)
            .min(view.1);
        self.window(start, end, |s| {
            let inactive = s.id.as_ref() != active;
            let mut test = |distance, zone| {
                if (distance, inactive) < score {
                    score = (distance, inactive);
                    best = Some((s.id.as_ref(), zone));
                }
            };
            for (time, zone) in [(s.start, "left"), (s.end, "right")] {
                let distance = (pos - time as f64).abs();
                if distance <= radius {
                    test(distance, zone);
                }
            }
            if pos >= s.start as f64 && pos <= s.end as f64 {
                test(f64::MAX, "move");
            }
        });
        best
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn span(i: usize, start: i64, end: i64) -> Span {
        Span {
            start,
            end,
            id: format!("item-{i}").into(),
            translated: i.is_multiple_of(2),
        }
    }

    #[test]
    fn long_overlap_ties_gaps_and_active_grips() {
        let mut index = Index::default();
        for s in [
            span(1, 0, 10000),
            span(2, 100, 200),
            span(3, 200, 300),
            span(4, 201, 600),
        ] {
            index.put(s);
        }
        let mut ids = Vec::new();
        index.window(200, 201, |s| ids.push(s.id.as_ref()));
        assert_eq!(ids, ["item-1", "item-3"]);
        assert_eq!(
            index.pick(200., 10., "item-3", (0, 1000)),
            Some(("item-3", "left"))
        );
        assert_eq!(
            index.pick(200., 10., "item-1", (0, 1000)),
            Some(("item-2", "right"))
        );
        assert_eq!(
            index.pick(201., 10., "item-3", (0, 1000)),
            Some(("item-4", "left"))
        );
        assert_eq!(
            index.pick(250., -1., "item-4", (0, 1000)),
            Some(("item-4", "move"))
        );
        assert_eq!(index.edges(200, 201).count(), 3);
    }

    #[test]
    fn local_edits_match_a_brute_force_oracle_including_nested_spans() {
        let mut index = Index::default();
        let mut expected = HashMap::new();
        let mut seed = 19_u64;
        for i in 0..6000 {
            seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
            let key = ((seed >> 32) % 903) as usize;
            let t = (seed % 30000) as i64;
            let s = span(key, t, t + (seed % 800) as i64 + 1);
            if i % 5 == 0 {
                assert_eq!(index.remove(&s.id), expected.remove(&key).is_some());
            } else {
                index.put(s.clone());
                expected.insert(key, s);
            }
            if i % 17 == 0 {
                let mut actual = Vec::new();
                index.window(t - 130, t + 100, |s| actual.push(s));
                let mut wanted = expected
                    .values()
                    .filter(|s| s.end > t - 130 && s.start < t + 100)
                    .collect::<Vec<_>>();
                wanted.sort();
                assert_eq!(actual, wanted);
                assert_eq!(index.edges.len(), 2 * expected.len());
                assert!(height(&index.root) < 18);
            }
        }
    }
}
