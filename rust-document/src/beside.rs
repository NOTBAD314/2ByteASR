//! Work nobody waits for: a list only files need, and giving back the memory of an older version.
use std::sync::{Mutex, OnceLock, mpsc};

type Work = Box<dyn FnOnce() + Send>;

/// One after the other on a thread of its own, or here if there is none.
pub(crate) fn run(work: impl FnOnce() + Send + 'static) {
    static QUEUE: OnceLock<Option<Mutex<mpsc::Sender<Work>>>> = OnceLock::new();
    let queue = QUEUE.get_or_init(|| {
        let (send, receive) = mpsc::channel::<Work>();
        let thread = std::thread::Builder::new().name("beside-edits".into());
        thread.spawn(move || receive.into_iter().for_each(|work| work())).ok()?;
        Some(Mutex::new(send))
    });
    let work: Work = Box::new(work);
    match queue.as_ref().and_then(|queue| queue.lock().ok()) {
        Some(queue) => {
            if let Err(mpsc::SendError(work)) = queue.send(work) {
                work();
            }
        }
        None => work(),
    }
}
