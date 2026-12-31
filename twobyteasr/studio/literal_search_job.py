"""Match frozen text entries outside the GUI event loop."""
from threading import Event, Thread

from .studio_text_tools import match_text_entries


def start_literal_job(entries, pattern, query, locks, guard=None):
    job = {'cancel': Event(), 'hits': []}

    def run():
        try:
            for offset in range(0, len(entries), 64):
                if job['cancel'].is_set():
                    return
                found = match_text_entries(entries[offset:offset + 64], pattern, query[1],
                                           regex=False, body_only=query[6], locked_ids=locks, guard=guard)
                job['hits'].extend(found)
        except Exception as exc:
            job['error'] = str(exc)[:200]

    job['thread'] = Thread(target=run, name='studio-literal-search', daemon=True)
    job['thread'].start()
    return job
