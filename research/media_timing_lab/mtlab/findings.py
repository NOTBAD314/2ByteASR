"""Names for what can go wrong (what a viewer notices) and for why (whose fault it is)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

SYMPTOMS = {
    'FRAME_MISSING': '少一格', 'FRAME_EXTRA': '多一格', 'FRAME_REPEATED': '畫面重複',
    'FRAME_WRONG': '來源影格錯誤', 'SEAM_DELETED_PICTURE': '接縫已刪除畫面', 'BLACK_FRAME': '非預期黑畫面',
    'TAIL_BLACK': '片尾黑幀', 'FRAME_UNREADABLE': '影格無法辨識', 'FRAME_BLENDED': '兩格畫面混合',
    'FRAME_TIME': '影格展示時間偏移', 'AUDIO_RESIDUE': '音訊殘留', 'AUDIO_GAP': '音訊斷裂',
    'AUDIO_SILENCE': '非預期音訊靜音', 'AUDIO_WRONG': '來源音訊錯誤', 'AUDIO_OFFSET': '音訊整體偏移',
    'AUDIO_LENGTH': '音訊長度不符', 'CUE_EARLY': '字幕提前出現', 'CUE_LATE': '字幕延後出現',
    'CUE_END_EARLY': '字幕提前消失', 'CUE_END_LATE': '字幕延後消失', 'CUE_MISSING': '字幕沒有出現',
    'DRIFT': '長時間累積漂移',
}
CAUSES = {
    'timing': '真正時間錯誤', 'lossy': '有損編碼誤差', 'decoder': '解碼器實作差異',
    'quantization': '時間量化', 'container': '容器允許的時間差異', 'rule': '取樣規則不同',
}
# A viewer sees or hears these whatever the reason, so rounding is no excuse for them.
ALWAYS_WRONG = {'SEAM_DELETED_PICTURE', 'TAIL_BLACK', 'BLACK_FRAME', 'AUDIO_RESIDUE', 'AUDIO_GAP', 'AUDIO_SILENCE',
                'DRIFT', 'CUE_MISSING', 'FRAME_BLENDED'}
EXCUSED = {'lossy', 'container', 'decoder'}


@dataclass
class Finding:
    symptom: str
    cause: str
    at: float                            # seconds from the start of the export
    frame: int | None = None             # output frame, where it applies
    count: int = 1
    amount: str = ''                     # how much: frames, samples, milliseconds
    detail: str = ''

    @property
    def serious(self) -> bool:
        if self.cause == 'timing':
            return True
        return self.symptom in ALWAYS_WRONG and self.cause not in EXCUSED

    def line(self) -> str:
        where = f'{self.at:.3f} 秒' + (f'（第 {self.frame} 格）' if self.frame is not None else '')
        times = f' ×{self.count}' if self.count > 1 else ''
        return (f'{"✗" if self.serious else "△"} {SYMPTOMS[self.symptom]}{times}｜{where}｜{self.amount}'
                f'｜原因：{CAUSES[self.cause]}｜{self.detail}')


@dataclass
class Report:
    plan: str
    export: str
    rule: str
    findings: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    inconclusive: bool = False           # too little could be judged to call it right

    @property
    def verdict(self) -> str:
        if any(f.serious for f in self.findings):
            return 'fail'
        return 'review' if self.inconclusive or any(f.cause in ('quantization', 'rule') for f in self.findings) else 'pass'

    def symptoms(self) -> set:
        return {f.symptom for f in self.findings}

    def add(self, *args, **kwargs):
        self.findings.append(Finding(*args, **kwargs))

    def to_dict(self) -> dict:
        return dict(schema='mtlab.report/1', verdict=self.verdict, plan=self.plan, export=self.export, rule=self.rule,
                    stats=self.stats, notes=self.notes,
                    findings=[dict(asdict(f), serious=f.serious, symptom_name=SYMPTOMS[f.symptom],
                                   cause_name=CAUSES[f.cause]) for f in self.findings])

    def text(self) -> str:
        word = {'pass': '通過', 'review': '需要判斷（只有量化或規則差異）', 'fail': '不通過'}[self.verdict]
        lines = [f'結果：{word}', f'剪輯計畫：{self.plan}', f'匯出檔：{self.export}', f'規則：{self.rule}']
        lines += [f'  {k}：{v}' for k, v in self.stats.items()]
        lines += [f.line() for f in self.findings] + [f'註：{n}' for n in self.notes]
        return '\n'.join(lines)
