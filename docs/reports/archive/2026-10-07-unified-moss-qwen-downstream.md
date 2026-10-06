# 统一候选MOSS/Qwen两cue下游取证

这份记录解释旧MOSS README的“首源码/首冻结原生输出相同，最终两字幕不同”。它不是新候选实际推理通过报告。固定A为`releases/local-moss-full-context-20261006/source-final`，固定B为`tmp/optional-models-20261006/build-final-r3/source`；材料只读，未按Git HEAD或版本号代替实际文件/行为核验。

保留原始任务`tmp/moss-full-context-20261006/real-full-r2`（job 4aed43007b3b4e128a3b75f6c166b508）与`frozen-full-r2`（job 4391c3d59d584eeca8f41768ad10214e）。两任务完整PCM均3572736 float32/16000Hz/223.296s，SHA `d097d6a8d361df4f4f6958d10c08aa393db570be0a55edec5a0c5cef30091cc8`；MOSS原生135段及相关FireRed参考相同。不得把后来覆盖的cache终态当作首次冷执行。

| 最终cue（0-based） | 原始segment | source最终字面 | frozen最终字面 | 下游原因 |
|---|---|---|---|---|
| 56，92783–94017ms，S02 | 49 | 温酒斩华雄啊哦 | 温酒斩华雄啊你 | MOSS为你、FireRed为哦；source Qwen投影为哦，双参考支持，legacy共识覆盖canonical粒子拒绝；frozen Qwen投影为啊，参考不一致保留MOSS你 |
| 117，165283–167083ms，S03 | 99 | 例如环境易散 | 例如环境易赛 | MOSS为散、FireRed为赛；source Qwen为散，不能以FireRed单票替换；frozen Qwen为赛，双参考非粒子规则采纳散→赛 |

首次可保存追溯的Qwen窗口字面已不同：91.59–109.87s的source是“温酒斩华雄啊！哦”，frozen是“温酒斩华雄啊！啊”；156.54–181.87s分别为“例如环境易散”/“例如环境易赛”。这些完整12窗从实际aligned.caption_arbitration.source_coverage中的已保存模型文字去重还原，不冒充未留存的decoder tensor。最终字幕的首次差异stage是`speaker-evidence/aligned.json`；corrected-before-editorial、polished、grouped-before-final-timing、final保持对应字面。不是字时间轴量化、术语库、云校对或AI分句造成。

两旧执行实际契约不同：source inprocess QWEN_RUNTIME使用真正媒体basename context（163字符，SHA `334650a91a7c64fc79d6b9ba9745cc8c6fc4ed4feda35ee58c4f36ebfe9fa4da`）、batch8（8+4）、max_new_tokens160及float32 tuple；frozen QWEN3-ASR_PROCESS使用shared_audio context（144字符，SHA `ab909ddb82b2af713a17e441dfb0feade4979fbeb490936dfab065fa4165c951`）、worker batch1/token512与PCM16 WAV量化。12窗范围相同；Torch2.11.0+cu128/CUDA12.8与GPU型号相同。无法把改变唯一归给其中一项，更不能凭猜测归为“同配置随机性”。

canonical arbitration会拒绝普通粒子你→哦，但legacy `_CONSENSUS_PARTICLES`漏哦/呃/嗯，`apply_reference_consensus_corrections`可绕过拒绝。已集成最小修订只补集合，保守保留MOSS你及未决哦参考；普通双支持散→赛与人工修改保护保留。这是拒绝规则一致性修复，未证明你/哦或散/赛哪个与原音正确。

独立W下`replay_downstream.py`用135保存原段+12真实窗口执行固定A/B实际production attach/reconcile；两基线各四目标全部复现。patched回放保守保持source的你，其余目标按保留证据规则执行。`fixed-MOSS-A-B-AST.json`显示核心MOSSworker/subtitle_core/Qwenworker等字节相同；asr/cache/correction/pipeline/strategy的具体AST差异与逐文件SHA另列，不能代替整个最终源树比较。

原始证据、精确JSON、重放脚本/分支module路径与SHA均在`tmp/unified-candidate-20261007/workspaces/moss-downstream-forensic/`：`forensic-inputs.json`、`target-stages.json`、`execution-events.json`、两份`*-qwen-preserved-windows.json`、`replay-A-r2.json`、`replay-B-r2.json`、`replay-patched-r2.json`及`MOSS_DOWNSTREAM_FORENSIC.md`。七项Qwen worker契约测试证明source/frozen同context/float32/policy、尾批完整与错误回执拒绝；不是实际模型推理。

为当前统一候选准备的`unified_actual_run_driver.py`只通过正常queue入口，source-A/frozen-A各冷执行；B/cache/host-A/B从已封存cache复制到新工作cache，源主稿/PID可区分；C/host-C独立小版原生session。共享原basename媒体、固定profile/正式role、逐run完成后立即封存cache；`verify_unified_runs.py`按实际文件与终态核验。该driver未由取证子任务执行，真实推理/正常GUI状态由PROJECT_STATE及当前计划记录。

旧封存产物及真实许可记录不改变；新报告不生成Release、安装器或最终声学结论。工程测试、许可放行与人工声学质量是独立状态。
