import json
from twobyteasr.recognition.task_journal import protected_paths


def test_backup_only_protects_audio_and_paid_result_without_restoring_files(tmp_path):
    job = tmp_path / 'sample'
    job.mkdir()
    backup = job / 'task.previous.json'
    record = dict(journal_version=1, job_id=job.name, status='interrupted',
                  task=dict(cache_files={'audio.npy': {}}, cache_directories={'chunks': {}},
                            remote_requests={'x': dict(raw_result_path='paid/result/1.json')}))
    backup.write_text(json.dumps(record), 'utf8')
    assert protected_paths(tmp_path) == {'chunks', 'audio.npy', 'paid'}
    assert list(job.iterdir()) == [backup]
    record['status'] = 'completed'
    (job / 'task.json').write_text(json.dumps(record), 'utf8')
    assert not protected_paths(tmp_path)


def test_candidate_input_and_original_pcm_survive_interrupted_retry(tmp_path):
    from twobyteasr.recognition.task_journal import TaskJournal
    journal = TaskJournal('a'*32, tmp_path)
    journal.record = dict(journal_version=1, job_id=journal.job_id, status='interrupted', task={}, result={})
    audio = tmp_path / 'candidate' / 'timeline.wav'
    original = tmp_path / 'audio_16k.npy'
    journal.event('candidate_input_reused', dict(input_path=str(audio), origin_pcm=str(original)))
    assert protected_paths(tmp_path) == {str(audio.parent), str(original)}
