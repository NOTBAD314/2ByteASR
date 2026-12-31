"""Read and verify recognition outputs away from the Qt event thread."""
import json
from pathlib import Path
from twobyteasr.i18n import tr
from ..projects.studio_project import load_project
from ..recognition.recognition_outcome import normalize_recognition_outcome
from ..recognition.reporting import DETAIL_EVENTS
from ..timeline.studio_edit_sequence import projected_cues


def _read_report(filename):
    try:
        raw = json.loads(Path(filename).read_bytes())
    except (ValueError,OSError,TypeError):
        return {}
    if not isinstance(raw,dict):
        return {}
    # Old reports can exceed 100 MB. Compute the legacy evidence-dependent
    # disposition summary before discarding individual observations.
    polish = raw.get('polishing_summary') or {}
    if not polish.get('disposition_counts'):
        from ..subtitle_rules.polish_disposition import summarize_dispositions
        final = {e.get('cue_id'):e['details'] for e in raw.get('events',()) if isinstance(e,dict)
                 and e.get('event')=='terminology_polish_final' and isinstance(e.get('details'),dict)}
        if final:
            raw['polishing_summary'] = dict(polish,disposition_counts=summarize_dispositions(final.values()))
    from ..recognition.reporting import completion_events
    raw['events'] = list(completion_events(raw.get('events',())))
    return raw


def _report_child(conn,path):
    try:
        conn.send(_read_report(path))
    finally:
        conn.close()


def read_report(path):
    if not path:
        return {}
    try:
        size = Path(path).stat().st_size
    except OSError:
        return {}
    if size < 8*1024*1024:
        return _read_report(path)
    # The stdlib JSON decoder holds the GIL. Decode bulky legacy documents
    # in an owned process and return only completion fields to the worker.
    import multiprocessing
    ctx = multiprocessing.get_context('spawn')
    receiver,sender = ctx.Pipe(False)
    proc = ctx.Process(target=_report_child,args=(sender,path),daemon=True)
    try:
        proc.start()
        sender.close()
        if not receiver.poll(60):
            raise TimeoutError('读取旧任务报告超时')
        return receiver.recv()
    finally:
        receiver.close()
        sender.close()
        if proc.pid is not None:
            proc.join(.5)
            if proc.is_alive():
                proc.terminate()
                proc.join(2)
            proc.close()


def prepare(result, references, language="zh", ai_ready=None):
    job_id = str(getattr(result, 'job_id', '') or '')
    prepared = []
    for item,reference in zip(result.results,references):
        report = read_report(item.report_json_path)
        report.setdefault('status', item.status)
        if item.status == 'failed' and report['status'] in {'success', 'completed', 'degraded_success', 'partial_recovery'}:
            # The report is written before the project is handed over. When that fails, the file did fail:
            # counted as partly done, nobody was told and the Studio kept waiting for the project.
            report['status'] = 'failed'
        if item.error and not report.get('error'):
            report['error'] = str(item.error)
        report_result = dict(report.get('result') or {})
        if item.status == 'failed' and item.error:
            from ..diagnostics.event_log import emit
            settings = (report.get('settings') or {}).get('models') or {}
            emit('recognition.task.failure', level='ERROR', result='failed',
                 task_id=str(getattr(item, 'job_id', '') or job_id or ''),
                 phase=report_result.get('failure_stage') or 'recognition',
                 media_probe_status=report_result.get('media_probe_status'),
                 error=str(item.error)[:4000],
                 models={key: settings.get(key) for key in ('primary_asr_backend',
                         'firered_asr_backend', 'qwen_asr_backend', 'qwen_alignment_profile',
                         'resolved_qwen_alignment_backend')})
        project = None
        project_error = ''
        if item.project_path:
            try:
                if job_id:
                    from ..recognition.recognition_result import verify_result_reference
                    if str(getattr(item, 'job_id', '')) != job_id:
                        raise ValueError('素材结果不属于当前识别任务。')
                    project = verify_result_reference(reference, project_path=item.project_path)
                else:
                    project = load_project(item.project_path)
            except (OSError, ValueError, TypeError) as exc:
                project_error = str(exc)
        elif item.status in {'success', 'degraded_success', 'partial_recovery'}:
            project_error = tr('本次任务没有保存可用的工程文件')
        if project:
            report_result.setdefault('cue_count', len(projected_cues(project)))
        report_result.setdefault('elapsed_seconds', item.elapsed_seconds)
        report['result'] = report_result
        outcome = normalize_recognition_outcome(report)
        from ..recognition.processing_recovery import refresh_completion_evidence
        evidence = dict(display_payload=report,outcome=outcome)
        refresh_completion_evidence(project,evidence)
        from .completion_summary import completion_summary
        effective=evidence['display_payload']
        evidence['prepared_summary'] = (language,id(project),getattr(getattr(project,'_studio_state_runtime',None),'revision',0),completion_summary(effective,evidence['outcome'],
            media_path=item.media_path,project_path=item.project_path,project_loaded=project is not None,
            project_cues=len(project.cues) if project else None,project_error=project_error,language=language,
            speakers=len({c.speaker_id for c in project.cues if c.speaker_id}) if project else None))
        if project and item.project_path:
            from .completion_ai_repair import plan_repair
            try:
                evidence['prepared_repair']=plan_repair(project,report,item.project_path)
            except (ValueError,TypeError,OSError):
                pass
        if ai_ready is not None:
            from ..recognition.run_diagnosis import diagnose_run,DiagnosisInput
            located=effective
            if not located.get('events') and item.status in {'failed','cancelled'}:
                from .run_diagnosis_dialog import locate_task_report
                located=locate_task_report(item.media_path,str(getattr(item,'job_id','') or '')) or effective
            try:
                evidence.update(diagnosis_report=located,diagnosis=diagnose_run(DiagnosisInput(
                    report=located,item_error=str(item.error or ''),ai_ready=ai_ready)))
            except (ValueError,TypeError,OSError):
                pass
        prepared.append((report,project,project_error,outcome,evidence))
    return prepared
