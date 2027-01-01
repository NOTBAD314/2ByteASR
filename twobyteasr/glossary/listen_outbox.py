"""Durable listen delivery. Only the accepted Studio snapshot selects live decisions.

Prepare before the Rust call. A rejected command cannot learn because it has
no matching stamp in Rust. Checkout and reopen reconcile against the current
stamp, never against a stale queue order. SQLite transactions on this separate
file serialize delivery, even while the sample store is temporarily locked.
"""
from contextlib import closing, contextmanager
import json
import logging
import sqlite3

from . import listen_learning, listen_samples

_LOG = logging.getLogger(__name__)


def _path():
    return listen_samples.path_for_samples().parent.parent / 'listen-delivery' / 'outbox.sqlite3'


@contextmanager
def _queue():
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, isolation_level=None, timeout=.25)
    try:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA secure_delete=ON')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('BEGIN IMMEDIATE')
        db.execute("""CREATE TABLE IF NOT EXISTS delivery(
            id TEXT PRIMARY KEY, project TEXT NOT NULL, item TEXT NOT NULL,
            payload TEXT, state TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '')""")
        db.execute('CREATE INDEX IF NOT EXISTS by_project ON delivery(project,item)')
        db.execute('CREATE TABLE IF NOT EXISTS retained(id TEXT PRIMARY KEY, prior TEXT NOT NULL)')
        yield db
        db.commit()
    finally:
        db.close()


def _scope(data):
    # Two files copied from the same project share its id, but not its history.
    # Keep the existing delivery.project column for unscoped in-memory callers.
    return data.get('delivery_scope') or data['project_id']


@contextmanager
def clear_barrier(source):
    """Serialize a full clear with delivery, even if the first sample never reached SQLite."""
    if source.resolve() != listen_samples.path_for_samples().resolve() or not _path().is_file():
        yield
        return
    with _queue() as db:
        # Checkpoints must not retry these proposals on the next project open.
        # Keep their ids to prevent duplicated submissions, discard personal data.
        db.execute("""UPDATE delivery SET state='excluded',reason='store_reset',payload=NULL
                      WHERE state!='excluded' OR payload IS NOT NULL""")
        db.execute('DELETE FROM retained')
        yield


def has_entries(delivery_scope):
    try:
        if _path().is_file():
            with _queue() as db:
                return db.execute('SELECT 1 FROM delivery WHERE project=? LIMIT 1', (delivery_scope,)).fetchone() is not None
    except Exception:
        _LOG.warning('Listen delivery queue unavailable')
    return False


def _epoch_at_proposal():
    """Read just the generation marker. Never create or migrate an unaccepted proposal's store."""
    path = listen_samples.path_for_samples()
    if not path.is_file():
        return ''
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=.05)) as db:
            return db.execute("SELECT value FROM meta WHERE key='epoch'").fetchone()[0]
    except (OSError, sqlite3.Error, TypeError):
        return None


def prepare(command, item, context, enabled=True, previous=None):
    """Persist intent before the proposal. A rejected edit cannot write to the sample store."""
    eligible = (enabled and command['made_by'] == 'user' and command['sound_checked'] is True
                and command['learning_eligibility']['eligible'] and bool(command['media_identity']))
    payload = None
    reason = 'unverified' if command['learning_eligibility']['eligible'] else 'excluded'
    if eligible:
        payload = json.dumps([command, item, context, _epoch_at_proposal()],
                             ensure_ascii=False, allow_nan=False, default=dict)
        reason = 'pending'
    with _queue() as db:
        cursor = db.execute("""INSERT OR IGNORE INTO delivery(id,project,item,payload,state,reason)
                              VALUES(?,?,?,?,?,?)""", (command['decision_id'], _scope(command),
                              command['item_id'], payload, 'queued' if eligible else 'excluded', reason))
        if (cursor.rowcount == 1 and previous and not eligible and reason == 'unverified'
                and command['decision'] == previous.get('decision') == 'keep_spoken'
                and previous.get('decision_id') and not command.get('replacement_text')):
            prior = previous['decision_id']
            retained = db.execute('''SELECT COALESCE(r.prior,d.id) FROM delivery d LEFT JOIN retained r ON d.id=r.id
                                     WHERE d.id=? AND d.project=? AND d.item=?''',
                                  (prior, _scope(command), command['item_id'])).fetchone()
            if retained:
                db.execute('INSERT INTO retained VALUES(?,?)', (command['decision_id'], retained[0]))
        return cursor.rowcount == 1


def cancel(decision_id):
    """Discard a proposal only if the outer transaction explicitly failed."""
    try:
        with _queue() as db:
            db.execute("DELETE FROM delivery WHERE id=? AND state IN ('queued','excluded')", (decision_id,))
            db.execute("DELETE FROM retained WHERE id=?", (decision_id,))
    except Exception:
        _LOG.warning('Rejected listen proposal remains inactive')


def retained_answers(keys):
    """Resolve a later unheard confirmation to the earlier heard answer without replaying delivery."""
    result = {}
    if _path().is_file():
        with closing(sqlite3.connect(_path().as_uri() + '?mode=ro', uri=True, timeout=.25)) as db:
            for start in range(0, len(keys), 256):
                batch = keys[start:start+256]
                params = ','.join('?' for _ in batch)
                result.update(db.execute(f'SELECT id,prior FROM retained WHERE id IN ({params})', batch))
    return result


def _observed(keys):
    """Read one coherent view of learning withdrawals, independent of project undo."""
    if not listen_samples.path_for_samples().is_file():
        return {}, '', False
    decisions = {}
    with listen_samples.Store(create=False) as store, store.transaction(write=False) as db:
        for start in range(0, len(keys), 256):
            batch = keys[start:start+256]
            params = ','.join('?' for _ in batch)
            # A learning rollback to an old project undo marks that decision
            # "revoked" too. Only a real project revoke is redoable here.
            decisions.update(db.execute(f"""
                SELECT d.id, CASE WHEN d.state='revoked' AND v.action='rollback'
                                  THEN 'rolled_back' ELSE d.state END
                FROM decisions d LEFT JOIN versions v ON v.version=d.revoked_at
                WHERE d.id IN ({params})""", batch))
            decisions.update(db.execute(f"SELECT decision,'forgotten' FROM forgotten WHERE decision IN ({params})", batch))
        return decisions, store.epoch(), bool(store.get('floor', 0))


def _deliver(row, wanted, snapshot, known, epoch, cleared):
    key, state = row['id'], row['state']
    if state == 'excluded':
        return state, row['reason']
    # If a crash separated the sample commit from our receipt, read the
    # decision first. Replaying record() on a revoked id would resurrect it.
    if known is not None and known not in ('active', 'revoked'):
        return 'excluded', 'taken_back'
    if known is None:
        if state != 'queued':
            # User cleared/deleted the sample, or it aged out of the 16-entry
            # decision history. Never recreate it from an old project.
            return 'excluded', 'no_longer_present'
        # The old three-part queue format predates the generation marker.
        command, item, context, *generation = json.loads(row['payload'])
        initial = generation[0] if generation else None
        if (initial and initial != epoch) or (not initial and cleared):
            return 'excluded', 'store_reset'
        if not wanted:
            return 'queued', 'pending'
        if (_scope(command) != _scope(snapshot) or command['project_id'] != snapshot['project_id']
                or command['media_identity'] != snapshot['generation_metadata'].get('media_identity')
                or command['media_path'] != snapshot['media']['path']):
            return 'queued', 'changed_source'
        answer = listen_learning.record(command, item=item, context=context)
        reason = answer['reason']
        if reason in ('busy', 'unreadable'):
            return state, reason
        return ('active' if answer['learned'] else 'excluded'), reason
    target = 'active' if wanted else 'revoked'
    if known != target:
        change = listen_learning.restore if wanted else listen_learning.revoke
        if not change(key):
            current = _observed([key])[0].get(key)
            if current not in ('active', 'revoked'):
                return 'excluded', 'taken_back'
            if current != target:
                return state, 'busy'
    return target, 'ok'


def reconcile(snapshot):
    """Return receipts by id. Leave transient failures recoverable, never fail a checkout."""
    result = {}
    try:
        if not _path().is_file():
            return result
        stamps = snapshot['studio_state'].get('current_issue_decisions') or {}
        with _queue() as db:
            rows = db.execute('''SELECT d.*, r.prior FROM delivery d LEFT JOIN retained r ON d.id=r.id
                                WHERE d.project=?''', (_scope(snapshot),)).fetchall()
            keys = [r['id'] for r in rows if r['state'] != 'excluded']
            known, epoch, cleared = _observed(keys) if keys else ({}, '', False)
            retained = {r['prior']: r['id'] for r in rows if r['prior'] and
                        (stamps.get(r['item']) or {}).get('decision_id') == r['id']}

            def wanted(row):
                return row['id'] in retained or (stamps.get(row['item']) or {}).get('decision_id') == row['id']
            # Retire superseded answers before restoring the earlier answer.
            for row in sorted(rows, key=wanted):
                active = wanted(row)
                state, reason = row['state'], row['reason']
                # A user may have removed the learning without moving the Studio head.
                # Check those changes even when the queue still says "active".
                if state != 'excluded':
                    try:
                        state, reason = _deliver(row, active, snapshot, known.get(row['id']), epoch, cleared)
                    except Exception:
                        reason = 'unreadable'
                    if (state, reason) != (row['state'], row['reason']):
                        db.execute('UPDATE delivery SET state=?,reason=?,payload=? WHERE id=?',
                                   (state, reason, row['payload'] if state == 'queued' else None, row['id']))
                result[row['id']] = dict(learned=state == 'active', reason=reason,
                                         pending=reason in ('busy', 'unreadable') or (active and state == 'queued'))
            for prior, current in retained.items():
                if result.get(prior, {}).get('learned'):
                    result[current] = dict(learned=True, reason='kept_earlier', pending=False)
    except Exception:
        _LOG.warning('Listen sample sync deferred until reopen or next history change')
        return {}
    return result
