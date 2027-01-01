// Shared by the command line and the opt-in in-process test driver.
mod ancestry;
mod beside;
use crate::model::{Document, Row, Track};
use serde::{Deserialize, Serialize};
use std::sync::Arc;
mod edit;
mod fields;
mod history;
mod listen;
mod model;
mod playback;
mod store;
mod studio;
mod words;
mod studio_ticket;
type RowEdit = (String, Option<Arc<Row>>, Option<Arc<Row>>);
#[derive(Default, Debug, Serialize, Deserialize)]
pub struct Delta {
    pub suffix: Option<(i64, i64)>,
    pub rows: Vec<RowEdit>,
    pub tracks: Vec<(String, Arc<Track>, Arc<Track>)>,
}
mod session;
