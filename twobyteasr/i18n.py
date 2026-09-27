"""UI language overlay (zh / en / ja).

The application's built-in strings are Chinese. This module overlays English
or Japanese translations at runtime by walking the widget tree, so the UI
can switch languages without touching every call site. Strings without a
translation entry are left untouched. The choice persists in
2byteasr_settings.json under the "ui" section.
"""

from __future__ import annotations

from twobyteasr.settings import load_runtime_settings, save_runtime_settings


# Keys are the normalized Chinese source strings; values are translations.
# Keep keys byte-identical to the widget text (after the "●  " decoration
# and surrounding whitespace are stripped).
_TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {
        # Header / window
        "智能游戏字幕工作台": "Smart Subtitle Workbench",
        "悬停查看字幕生成流程": "Hover to see the subtitle pipeline",
        # Settings page
        "本批字幕内容设置": "Subtitle settings for this batch",
        "本地素材": "Local media",
        "可把视频 / 音频拖到窗口，或点击右侧选择":
            "Drag video / audio into the window, or click to choose",
        "选择素材": "Choose media",
        "游戏 / 内容名称": "Game / Content Name",
        "选择历史记录或内置游戏，也可以直接输入；留空为通用模式":
            "Pick history or a built-in game, or type a new one; empty = generic mode",
        "点击右侧箭头选择历史记录或内置游戏；输入新名称也会自动保存":
            "Click the arrow for history / built-in games; a new name is saved automatically",
        "游戏术语增强": "Game term boost",
        "本地图鉴候选 + 联网复核；PVP 内容建议开启":
            "Local lexicon candidates + online review; recommended for PvP",
        "启用术语增强（本地图鉴候选 + 联网复核，PVP 时勾选）":
            "Enable term boost (local lexicon + online review; tick for PvP)",
        "添加专名（角色名 / 技能名 / 物品名），回车确认":
            "Add a proper noun (character / skill / item), Enter to confirm",
        "手动确认的专名会作为强参考参与本地校对，也会进入联网复核候选":
            "Manually confirmed terms act as strong references in local proofreading and online review",
        "添加术语": "Add term",
        "内置词表（角色 / 技能名）可在“管理已学习术语”中查看":
            "Built-in lexicon (characters / skills) is listed under “Manage learned terms”",
        "输出疑似吞字幕复核轨": "Output review track for suspected missing subtitles",
        "默认关闭，不影响主播分轨；复核轨保存到项目 review_tracks/":
            "Off by default; does not affect speaker tracks; saved to review_tracks/",
        "预计主播人数": "Expected speakers",
        "自动": "Auto",
        "管理已学习术语": "Manage learned terms",
        "术语库与学习记录": "Term library & learning history",
        "AI 模型与密钥": "AI Models & Keys",
        "全文断句使用 AI（关闭后使用本地规则）":
            "Use AI for segmentation (off = local rules)",
        "修改配置": "Edit",
        "同一云端模型负责字幕校对与全文断句（推荐）":
            "One cloud model handles proofreading and punctuation (recommended)",
        "字幕校对模型": "Subtitle proofreading model",
        "全文断句模型": "Sentence segmentation model",
        "两阶段共用新填写的校对密钥":
            "Both stages share the newly entered proofreading key",
        "查看项目内置提示词": "View built-in prompts",
        "保存 AI 配置": "Save AI config",
        "供应商、模型、地址和新填写的密钥可在这里单独保存":
            "Provider, model, URL and a newly entered key can be saved here",
        "服务商预设": "Provider preset",
        "模型名称": "Model name",
        "API 地址": "API URL",
        "API 密钥": "API Key",
        "已配置：": "Configured: ",
        "请输入 API Key": "Enter API Key",
        "测试连接": "Test connection",
        "已配置": "Configured",
    "未配置密钥": "No key configured",
    "未配置": "Not configured",
    "已就绪": "Ready",
    "需要下载": "Download needed",
    "配置 API": "Configure API",
    "安装模型": "Install model",
    "Qwen 本地": "Qwen local",
    "已关闭 · 使用本地断句规则": "Off · using local segmentation rules",
    "选择 API 厂商、模型并填写 API Key": "Choose an API provider and model, then enter an API key",
        "密钥已保存": "Key saved",
        "尚未配置密钥": "No key configured yet",
        "阿里云百炼": "Alibaba Bailian",
        "OpenAI 兼容": "OpenAI Compatible",
        "高级设置（缓存与覆盖）": "Advanced (cache & overwrite)",
        "刷新字幕校对缓存": "Refresh proofreading cache",
        "刷新全文断句缓存": "Refresh segmentation cache",
        "覆盖已有结果": "Overwrite existing",
        "跳过已有结果": "Skip existing",
        "已有结果则报错": "Error if exists",
        "已有字幕：": "Existing subtitles: ",
        "开始生成字幕": "Start subtitles",
        "取消": "Cancel",
        # Progress page
        "2ByteASR 正在制作字幕": "2ByteASR is generating subtitles",
        "正在准备任务…": "Preparing task…",
        "本地识别": "Local recognition",
        "转写与主播": "Transcription & speakers",
        "字幕校对": "Subtitle proofreading",
        "模型安全纠错": "Model-safe correction",
        "全文断句": "Sentence segmentation",
        "语义与时间轴": "Semantics & timeline",
        "字幕导出": "Subtitle export",
        "文稿与报告": "Drafts & reports",
        "当前步骤": "Current step",
        "等待启动": "Waiting to start",
        "准备检查运行环境": "Preparing to check the runtime",
        "运行环境需要更新": "The runtime needs an update",
        "当前环境与此版本 2ByteASR 不兼容":
            "This environment is not compatible with this version of 2ByteASR",
        "立即修复": "Repair now",
        "下载源": "Download source",
        "怎么识别": "How to recognize",
        "打开模型工坊": "Open model workshop",
        "高级选项": "Advanced options",
        "排序与筛选": "Sort & filter",
        "状态：等待素材": "Status: waiting for media",
        "自动": "Automatic",
        "HF 国内镜像": "HF China mirror",
        "HF 镜像（可能回源官方）": "HF mirror (may fall back to the official host)",
        "Hugging Face 官方": "Hugging Face official",
        "查看详情": "View details",
        "Main 运行环境已修复": "The Main runtime has been repaired",
        "MOSS 运行环境已修复": "The MOSS runtime has been repaired",
        "Main/MOSS 运行环境已修复": "The Main/MOSS runtimes have been repaired",
        "正在修复运行环境，请稍候…": "Repairing the runtime, please wait…",
        "只重建不兼容的环境，成功后才会替换。":
            "Only incompatible environments are rebuilt, and they replace the old ones only after a successful check.",
        "修复未完成，原环境已保留。": "Repair did not finish. The previous environment was kept.",
        "尚无运行中的子任务": "No running subtask",
        "任务动态": "Task feed",
        "结构化进度": "Structured progress",
        "完整运行日志": "Full run log",
        "已接入原 CMD 输出": "Streaming the original CMD output",
        "运行日志会同步保存在项目报告中":
            "The run log is also saved in the project report",
        "安全取消": "Cancel safely",
        # Result page
        "任务完成": "Task finished",
        "任务与输出": "Tasks & outputs",
        "本次完整运行日志": "Full run log",
        "成功与失败均保留": "Successes and failures are both kept",
        "打开报告目录": "Open report folder",
        "完成": "Done",
        # Workflow strip
        "字幕生成流程": "Subtitle pipeline",
        "语音转写": "Speech transcription",
        "识别错误修正": "Recognition error fixing",
        "添加标点与分句": "Add punctuation & breaks",
        "导出": "Export",
        "生成字幕文件": "Generate subtitle files",
        # Additional static strings (badges, dialogs, status)
        "关闭": "Close",
        "知道了": "Got it",
        "重试": "Retry",
        "准备": "Ready",
        "等待": "Waiting",
        "开始": "Start",
        "回退": "Rollback",
        "跳过": "Skip",
        "失败": "Failed",
        "成功": "Succeeded",
        "警告": "Warning",
        "致命": "Fatal",
        "缓存": "Cache",
        "素材": "Media",
        "运行中": "Running",
        "任务运行中": "Task in progress",
        "当前任务正在处理，请结束后再拖入新素材。": "A task is running; drop new media after it finishes.",
        "并行运行中": "Running in parallel",
        "进行中": "In progress",
        "已完成": "Completed",
        "已确认": "Confirmed",
        "批次": "Batch",
        "等待素材": "Waiting for media",
        "还没有素材": "No media yet",
        "并行": "Parallel",
        "自愈": "Self-heal",
        "已停止写入": "Stopped writing",
        "缓存命中": "Cache hit",
        "缓存写入": "Cache write",
        "联网核验": "Online check",
        "任务提醒": "Task notice",
        "需要处理": "Needs attention",
        "需处理": "Needs attention",
        "处理完成": "Processed",
        "已学习术语": "Learned terms",
        "已学习 / 手动添加的术语": "Learned / manually added terms",
        "展开历史记录与内置游戏": "Expand history and built-in games",
        "当前模型": "Current model",
        "统一校对与断句模型": "Unified proofreading & segmentation model",
        "项目内置提示词": "Built-in prompts",
        "关闭提示": "Dismiss",
        "删除所选": "Delete selected",
        "该术语已存在或内容为空。": "This term already exists or is empty.",
        "请先输入或选择游戏 / 内容名称。": "Choose or type a game / content name first.",
        "要安全取消当前任务并关闭窗口吗？": "Cancel the current task safely and close the window?",
        "请先拖入或选择视频 / 音频文件。": "Drop or choose a video / audio file first.",
        "任务仍在运行": "Task still running",
        "任务已取消": "Task cancelled",
        "任务未能启动": "Task failed to start",
        "字幕生成失败": "Subtitle generation failed",
        "字幕生成完成": "Subtitle generation finished",
        "字幕生成部分失败": "Some subtitle tasks failed",
        "字幕任务已取消": "Subtitle task cancelled",
        "字幕任务异常中止": "Subtitle task aborted",
        "任务结果已同步到工作台": "Results synced to the workbench",
        "有未保存的 AI 配置修改": "Unsaved AI configuration changes",
        "AI 配置与密钥已保存，重启后仍会保留": "AI config and keys saved; they persist after restart",
        "AI 配置未保存": "AI configuration not saved",
        "连接成功": "Connection successful",
        "正在测试…": "Testing…",
        "正在安全取消…": "Cancelling safely…",
        "把视频或音频拖到这里": "Drop video or audio here",
        "把文件放入这里": "Drop files here",
        "支持多选；也可以点击右侧“选择素材”": "Multi-select supported; or click “Choose media” on the right",
        "请选择一个或多个原视频 / 音频文件": "Select one or more source videos / audio files",
        "可继续拖入另一批素材，或点击右侧重新选择": "Drop another batch or click to re-choose",
        "当前没有并行子任务，正在进行阶段切换": "No parallel subtasks; switching stages",
        "将在当前可安全停止的阶段边界退出": "Will exit at the next safe stage boundary",
        "已发出安全取消请求，正在等待当前阶段收尾": "Safe-cancel requested; waiting for the current stage to finish",
        "正在衔接下一阶段": "Preparing the next stage",
        "阶段衔接": "Stage transition",
        # First-run wizard / retry / single instance
        "首次使用引导": "First-run guide",
        "欢迎使用 2ByteASR": "Welcome to 2ByteASR",
        "拖入视频或音频即可生成字幕，下面三步一分钟搞定。":
            "Drop a video or audio file to generate subtitles; three quick steps below.",
        "界面语言：": "Interface language: ",
        "硬件检测：": "Hardware check: ",
        "已检测到 NVIDIA CUDA GPU：": "NVIDIA CUDA GPU detected: ",
        "未检测到可用的 NVIDIA CUDA GPU：MOSS 无法运行，请先安装 NVIDIA 驱动并确保 GPU 对本机可见。":
            "No usable NVIDIA CUDA GPU detected. MOSS cannot run; install the NVIDIA driver and make the GPU visible to this system.",
        "使用方式：\n1. 双击 2ByteASR.exe（或把视频/音频直接拖到它上面）\n2. 可继续拖入更多素材，选择游戏名称后点击「开始生成字幕」\n3. 字幕与剪映文稿生成在素材同目录（xxx_剪映文稿.srt）":
            "How to use:\n1. Double-click 2ByteASR.exe (or drop video/audio onto it)\n2. Drop more media, pick a game name, click “Start subtitles”\n3. Subtitles are saved next to the source media (xxx_剪映文稿.srt)",
        "开始使用": "Get started",
        "重试失败项": "Retry failed",
        "打开字幕目录": "Open subtitle folder",
        "2ByteASR 已在运行": "2ByteASR is already running",
        "检测到另一个 2ByteASR 实例正在运行，请先关闭它再启动。":
            "Another 2ByteASR instance is running; close it before starting again.",
    },
    "ja": {
        # Header / window
        "智能游戏字幕工作台": "スマート字幕ワークベンチ",
        "悬停查看字幕生成流程": "ホバーで字幕生成フローを表示",
        # Settings page
        "本批字幕内容设置": "このバッチの字幕設定",
        "本地素材": "ローカル素材",
        "可把视频 / 音频拖到窗口，或点击右侧选择":
            "動画・音声をウィンドウにドラッグするか、右側をクリックして選択",
        "选择素材": "素材を選択",
        "游戏 / 内容名称": "ゲーム・コンテンツ名",
        "选择历史记录或内置游戏，也可以直接输入；留空为通用模式":
            "履歴または内蔵ゲームを選択、直接入力も可。空欄は汎用モード",
        "点击右侧箭头选择历史记录或内置游戏；输入新名称也会自动保存":
            "右の矢印で履歴・内蔵ゲームを選択。新規入力は自動保存されます",
        "游戏术语增强": "ゲーム用語強化",
        "本地图鉴候选 + 联网复核；PVP 内容建议开启":
            "ローカル図鑑候補＋オンライン再確認。PVP では推奨",
        "启用术语增强（本地图鉴候选 + 联网复核，PVP 时勾选）":
            "用語強化を有効化（ローカル図鑑＋オンライン再確認。PVP 時はオン）",
        "添加专名（角色名 / 技能名 / 物品名），回车确认":
            "固有名詞を追加（キャラ・スキル・アイテム名）、Enter で確定",
        "手动确认的专名会作为强参考参与本地校对，也会进入联网复核候选":
            "手動確定した用語はローカル校閲の強参照になり、オンライン再確認の候補にも入ります",
        "添加术语": "用語を追加",
        "内置词表（角色 / 技能名）可在“管理已学习术语”中查看":
            "内蔵用語表（キャラ・スキル名）は「学習済み用語の管理」で確認できます",
        "输出疑似吞字幕复核轨":
            "字幕欠落が疑われる箇所の確認トラックを出力",
        "默认关闭，不影响主播分轨；复核轨保存到项目 review_tracks/":
            "デフォルトオフ。話者別トラックには影響しません。review_tracks/ に保存",
        "预计主播人数": "予想話者数",
        "自动": "自動",
        "管理已学习术语": "学習済み用語を管理",
        "术语库与学习记录": "用語ライブラリと学習履歴",
        "AI 模型与密钥": "AIモデルとキー",
        "全文断句使用 AI（关闭后使用本地规则）":
            "全文の区切りに AI を使用（オフ＝ローカルルール）",
        "修改配置": "設定変更",
        "同一云端模型负责字幕校对与全文断句（推荐）":
            "1つのクラウドモデルで校閲と全文句読点を担当（推奨）",
        "字幕校对模型": "字幕校閲モデル",
        "全文断句模型": "全文句読点モデル",
        "两阶段共用新填写的校对密钥":
            "両段階で新しい校閲キーを共有",
        "查看项目内置提示词": "内蔵プロンプトを表示",
        "保存 AI 配置": "AI設定を保存",
        "供应商、模型、地址和新填写的密钥可在这里单独保存":
            "プロバイダ・モデル・URL・新規キーをここで個別に保存できます",
        "服务商预设": "プロバイダプリセット",
        "模型名称": "モデル名",
        "API 地址": "API URL",
        "API 密钥": "APIキー",
        "已配置：": "設定済み：",
        "请输入 API Key": "APIキーを入力",
        "测试连接": "接続テスト",
        "已配置": "設定済み",
        "未配置密钥": "キー未設定",
        "密钥已保存": "キー保存済み",
        "尚未配置密钥": "キー未設定",
        "阿里云百炼": "アリババ百炼",
        "OpenAI 兼容": "OpenAI 互換",
        "高级设置（缓存与覆盖）": "詳細設定（キャッシュと上書き）",
        "刷新字幕校对缓存": "校閲キャッシュを更新",
        "刷新全文断句缓存": "句読点キャッシュを更新",
        "覆盖已有结果": "既存結果を上書き",
        "跳过已有结果": "既存結果をスキップ",
        "已有结果则报错": "既存結果ならエラー",
        "已有字幕：": "既存字幕：",
        "开始生成字幕": "字幕生成を開始",
        "取消": "キャンセル",
        # Progress page
        "2ByteASR 正在制作字幕": "2ByteASR は字幕を生成中",
        "正在准备任务…": "タスクを準備中…",
        "本地识别": "ローカル認識",
        "转写与主播": "転写と話者",
        "字幕校对": "字幕校閲",
        "模型安全纠错": "モデル安全訂正",
        "全文断句": "全文句読点",
        "语义与时间轴": "意味とタイムライン",
        "字幕导出": "字幕エクスポート",
        "文稿与报告": "文稿とレポート",
        "当前步骤": "現在のステップ",
        "等待启动": "起動待ち",
        "准备检查运行环境": "実行環境を確認中",
        "运行环境需要更新": "実行環境の更新が必要です",
        "当前环境与此版本 2ByteASR 不兼容":
            "現在の環境はこのバージョンの 2ByteASR と互換性がありません",
        "立即修复": "今すぐ修復",
        "下载源": "ダウンロード元",
        "怎么识别": "認識方法",
        "打开模型工坊": "モデル工房を開く",
        "高级选项": "詳細オプション",
        "排序与筛选": "並べ替えと絞り込み",
        "状态：等待素材": "状態：素材待ち",
        "自动": "自動",
        "HF 国内镜像": "HF 国内ミラー",
        "HF 镜像（可能回源官方）": "HF ミラー（公式ホストへ戻る場合があります）",
        "Hugging Face 官方": "Hugging Face 公式",
        "查看详情": "詳細を見る",
        "Main 运行环境已修复": "Main 実行環境を修復しました",
        "MOSS 运行环境已修复": "MOSS 実行環境を修復しました",
        "Main/MOSS 运行环境已修复": "Main/MOSS 実行環境を修復しました",
        "正在修复运行环境，请稍候…": "実行環境を修復しています。しばらくお待ちください…",
        "只重建不兼容的环境，成功后才会替换。":
            "互換性のない環境だけを再構築し、検査に成功してから切り替えます。",
        "修复未完成，原环境已保留。": "修復は完了していません。元の環境は保持されています。",
        "尚无运行中的子任务": "実行中のサブタスクはありません",
        "任务动态": "タスク状況",
        "结构化进度": "構造化進捗",
        "完整运行日志": "完全な実行ログ",
        "已接入原 CMD 输出": "元の CMD 出力を表示",
        "运行日志会同步保存在项目报告中":
            "実行ログはプロジェクトレポートにも保存されます",
        "安全取消": "安全にキャンセル",
        # Result page
        "任务完成": "タスク完了",
        "任务与输出": "タスクと出力",
        "本次完整运行日志": "今回の完全な実行ログ",
        "成功与失败均保留": "成功も失敗も保持",
        "打开报告目录": "レポートフォルダを開く",
        "完成": "完了",
        # Workflow strip
        "字幕生成流程": "字幕生成フロー",
        "语音转写": "音声転写",
        "识别错误修正": "認識エラー修正",
        "添加标点与分句": "句読点と分句を追加",
        "导出": "エクスポート",
        "生成字幕文件": "字幕ファイルを生成",
        # Additional static strings (badges, dialogs, status)
        "关闭": "閉じる",
        "知道了": "了解",
        "重试": "再試行",
        "准备": "準備",
        "等待": "待機",
        "开始": "開始",
        "回退": "ロールバック",
        "跳过": "スキップ",
        "失败": "失敗",
        "成功": "成功",
        "警告": "警告",
        "致命": "致命的",
        "缓存": "キャッシュ",
        "素材": "素材",
        "运行中": "実行中",
        "任务运行中": "タスク実行中",
        "当前任务正在处理，请结束后再拖入新素材。": "タスク実行中です。終了後に素材をドロップしてください。",
        "并行运行中": "並列実行中",
        "进行中": "進行中",
        "已完成": "完了",
        "已确认": "確認済み",
        "批次": "バッチ",
        "等待素材": "素材待ち",
        "还没有素材": "素材がまだありません",
        "并行": "並列",
        "自愈": "自己修復",
        "已停止写入": "書き込み停止",
        "缓存命中": "キャッシュヒット",
        "缓存写入": "キャッシュ書き込み",
        "联网核验": "オンライン確認",
        "任务提醒": "タスク通知",
        "需要处理": "処理が必要",
        "需处理": "処理が必要",
        "处理完成": "処理完了",
        "已学习术语": "学習済み用語",
        "已学习 / 手动添加的术语": "学習済み・手動追加の用語",
        "展开历史记录与内置游戏": "履歴と内蔵ゲームを展開",
        "当前模型": "現在のモデル",
        "统一校对与断句模型": "統一校閲・句読点モデル",
        "项目内置提示词": "内蔵プロンプト",
        "关闭提示": "閉じる",
        "删除所选": "選択を削除",
        "该术语已存在或内容为空。": "この用語は既に存在するか、空です。",
        "请先输入或选择游戏 / 内容名称。": "先にゲーム・コンテンツ名を入力または選択してください。",
        "要安全取消当前任务并关闭窗口吗？": "現在のタスクを安全にキャンセルしてウィンドウを閉じますか？",
        "请先拖入或选择视频 / 音频文件。": "先に動画・音声ファイルをドロップまたは選択してください。",
        "任务仍在运行": "タスクは実行中です",
        "任务已取消": "タスクはキャンセルされました",
        "任务未能启动": "タスクを開始できませんでした",
        "字幕生成失败": "字幕生成に失敗しました",
        "字幕生成完成": "字幕生成が完了しました",
        "字幕生成部分失败": "一部の字幕タスクが失敗しました",
        "字幕任务已取消": "字幕タスクはキャンセルされました",
        "字幕任务异常中止": "字幕タスクが異常終了しました",
        "任务结果已同步到工作台": "結果はワークベンチに同期されました",
        "有未保存的 AI 配置修改": "未保存の AI 設定変更があります",
        "AI 配置与密钥已保存，重启后仍会保留": "AI 設定とキーを保存しました。再起動後も保持されます",
        "AI 配置未保存": "AI 設定は未保存です",
        "连接成功": "接続成功",
        "正在测试…": "テスト中…",
        "正在安全取消…": "安全にキャンセル中…",
        "把视频或音频拖到这里": "動画・音声をここにドロップ",
        "把文件放入这里": "ファイルをここにドロップ",
        "支持多选；也可以点击右侧“选择素材”": "複数選択可。右側の「素材を選択」も利用できます",
        "请选择一个或多个原视频 / 音频文件": "元の動画・音声ファイルを1つ以上選択してください",
        "可继续拖入另一批素材，或点击右侧重新选择": "別の素材をドロップするか、右側から選び直せます",
        "当前没有并行子任务，正在进行阶段切换": "並列サブタスクはなく、段階を切り替え中です",
        "将在当前可安全停止的阶段边界退出": "安全に停止できる段階境界で終了します",
        "已发出安全取消请求，正在等待当前阶段收尾": "安全キャンセルを要求しました。現在の段階の完了を待っています",
        "正在衔接下一阶段": "次の段階を準備中",
        "阶段衔接": "段階遷移",
        # First-run wizard / retry / single instance
        "首次使用引导": "初回セットアップ",
        "欢迎使用 2ByteASR": "2ByteASR へようこそ",
        "拖入视频或音频即可生成字幕，下面三步一分钟搞定。":
            "動画・音声をドロップすると字幕を生成できます。次の3ステップで完了します。",
        "界面语言：": "表示言語：",
        "硬件检测：": "ハードウェア確認：",
        "已检测到 NVIDIA CUDA GPU：": "NVIDIA CUDA GPU を検出：",
        "未检测到可用的 NVIDIA CUDA GPU：MOSS 无法运行，请先安装 NVIDIA 驱动并确保 GPU 对本机可见。":
            "利用可能な NVIDIA CUDA GPU がありません。MOSS は実行できません。NVIDIA ドライバーを導入し、GPU をシステムから認識できるようにしてください。",
        "使用方式：\n1. 双击 2ByteASR.exe（或把视频/音频直接拖到它上面）\n2. 可继续拖入更多素材，选择游戏名称后点击「开始生成字幕」\n3. 字幕与剪映文稿生成在素材同目录（xxx_剪映文稿.srt）":
            "使い方：\n1. 2ByteASR.exe をダブルクリック（動画・音声をドロップも可）\n2. 素材を追加し、ゲーム名を選んで「字幕生成を開始」\n3. 字幕は素材と同じフォルダに保存（xxx_剪映文稿.srt）",
        "开始使用": "はじめる",
        "重试失败项": "失敗項目を再試行",
        "打开字幕目录": "字幕フォルダを開く",
        "2ByteASR 已在运行": "2ByteASR は実行中です",
        "检测到另一个 2ByteASR 实例正在运行，请先关闭它再启动。":
            "別の 2ByteASR が実行中です。先に閉じてから起動してください。",
    },
}

# Refinement pass: pages that are mounted after the original home page (the
# workshop, terminology library, history and their dialogs) use the same
# source-key overlay.  Keeping this as one resource table avoids a second,
# partial translation system in those feature modules.  Japanese deliberately
# falls back to these English strings until a reviewed Japanese copy pass is
# available; zh/en are the supported product languages for this release.
_REFINEMENT_EN: dict[str, str] = {
    # Shared navigation / home work area
    "返回字幕识别": "Back to subtitles",
    "模型工坊": "Model workshop",
    "术语库": "Term library",
    "识别记录": "Recognition history",
    "工作台": "Workspace",
    "本批字幕": "Subtitle batch",
    "依次确认素材、当前内容、启用词库和识别方案": "Confirm media, content, term libraries and the recognition plan in order",
    "可把视频 / 音频拖到窗口，或按回车选择": "Drag video / audio here, or press Enter to choose",
    "当前内容": "Current content",
    "通用内容": "General content",
    "启用词库": "Enabled term libraries",
    "+ 添加": "+ Add",
    "识别方案": "Recognition plan",
    "三个角色协作，可点击任一模型卡进行更换": "Three roles work together. Click any model card to change it.",
    "主力转写模型": "Primary transcription model",
    "文字复核模型": "Text review model",
    "字幕时间轴": "Timeline",
    "AI 服务": "AI service",
    "API 服务": "API service",
    "API 模型": "API model",
    "可单独保存，API 密钥使用 Windows DPAPI 加密": "Save separately; API keys are protected with Windows DPAPI.",
    "API 设置教程": "API setup guide",
    "保存识别后端": "Save recognition backends",
    "AI 智能断句": "AI smart segmentation",
    "主力转写": "Transcription",
    "文字复核": "Text review",
    "质量优先": "Accuracy",
    "当前组合": "Current bundle",
    "模型组合健康": "Model bundle health",
    "在线 · API": "Online · API",
    "卸载": "Uninstall",
    "★ 当前主力转写": "★ Current primary transcription",
    "个模型可用": "models available",
    "关闭后不请求断句模型，也不需要断句 API Key；将使用 MOSS 自然语句、FireRed 停顿与本地护栏断句。": "When off, no segmentation model or API key is used. MOSS phrasing, FireRed pauses and local safeguards are used instead.",
    "复核轨 · 预计主播人数": "Review track · expected speakers",
    "刷新校对 / 断句缓存 · 覆盖策略": "Proofreading / segmentation cache · overwrite policy",
    "本批已启用": "Enabled for this batch",
    "识别方案与 3 个词库已就绪": "Recognition plan and 3 term libraries are ready",
    "可以开始生成字幕": "Ready to generate subtitles",
    "检查更新": "Check for updates",
    "当前任务状态": "Current task status",
    "最小化": "Minimize",
    "最大化": "Maximize",
    "还原窗口": "Restore window",
    # Workshop
    "按角色组合识别能力；每个角色都可替换、关闭或改用在线 API。": "Combine recognition capabilities by role. Each role can be switched, disabled or moved to an online API.",
    "AI 模型 / 智能断句": "AI models / smart segmentation",
    "高级设置 / 任务设置": "Advanced / task settings",
    "搜索模型或使用场景": "Search models or use cases",
    "排序与筛选": "Sort & filter",
    "排序": "Sort",
    "筛选": "Filter",
    "推荐": "Best",
    "准确度": "Accuracy",
    "速度": "Speed",
    "体积": "Size",
    "本地": "Local",
    "在线": "Online",
    "已安装": "Installed",
    "未安装": "Not installed",
    "没有符合当前筛选的模型。": "No models match the current filters.",
    "能力概览": "Capability overview",
    "安装与兼容": "Installation & compatibility",
    "查看技术说明": "View technical notes",
    "校验并修复": "Verify & repair",
    "卸载模型": "Uninstall model",
    "模型切换只影响下一次字幕任务": "A model change affects the next subtitle task only.",
    "个模型可用": "models available",
    "已安装 ": "Installed ",
    "未安装 ": "Not installed ",
    "存储管理": "Storage",
    "存储管理即将提供。": "Storage management is coming soon.",
    "尚未接入": "Not integrated yet",
    "下载": "Download",
    "已下载 · 接入中": "Downloaded · integrating",
    "配置": "Configure",
    "使用": "Use",
    "已选": "Selected",
    "已关闭 / 仅 TXT": "Disabled / TXT only",
    "待配置": "Needs configuration",
    "当前使用": "Currently in use",
    "在线 · 已配置": "Online · configured",
    "在线 · 未配置": "Online · not configured",
    "尚未安装": "Not installed yet",
    "规划中": "Planned",
    "本地磁盘占用（预计）": "Estimated local disk use",
    "依次尝试 ModelScope、HF 镜像与官方源；HF 镜像可能回源官方，可断点续传。": "Tries ModelScope, an HF mirror, then the official host. The mirror may fall back to the official host; resumable downloads are supported.",
    "下载并安装": "Download & install",
    "选择模型": "Choose a model",
    "可直接下载、安装、使用或切换；模型工坊保留全部参数和高级信息。": "Download, install, use or switch here. The workshop keeps all parameters and advanced information.",
    "当前：": "Current: ",
    "尚未选择": "Not selected",
    "所选模型组合": "Selected model combination",
    "打开官方项目或模型介绍": "Open official project or model page",
    "模型文件可先下载；当前角色适配尚未完成，不会替换现有后端。": "The model files can be downloaded first. The current role integration is not finished, so the existing backend will not be replaced.",
    "在设置页保存对应服务的模型、地址与 API Key。": "Save that service's model, URL and API key in Settings.",
    "在线 API：音频会发送到你配置的服务商；是否保留、计费与数据地域由该服务商决定。": "Online API: audio is sent to the configured provider. Retention, billing and data region are controlled by that provider.",
    "本地模型：音频在本机处理；下载时需要网络，识别阶段可以离线运行。": "Local model: audio is processed on this machine. Network is required for downloading, but recognition can run offline.",
    "云端推理，需要 API Key 和网络。": "Cloud inference; requires an API key and network access.",
    "本机运行，预计占用 ": "Runs locally; estimated use: ",
    "2ByteASR 实现标识：": "2ByteASR implementation id: ",
    "模型文件可先下载；当前角色适配尚未完成，不会替换现有后端。": "The model files can be downloaded first. The current role integration is not finished, so the existing backend will not be replaced.",
    "准确度：": "Accuracy: ",
    "；速度：": "; Speed: ",
    "这是 2ByteASR 的相对选型提示，不是官方跑分，也不保证你的机器上相同。": "This is a relative selection guide in 2ByteASR, not an official benchmark and not a promise of the same results on your machine.",
    "输入音频；输出供字幕流程使用的文字或时间信息。": "Input: audio. Output: text or timing information used by the subtitle workflow.",
    "实际效果会受音频质量、语言和硬件配置影响。": "Real-world results depend on audio quality, language and hardware.",
    "识别流程中的可替换模型组件。": "A replaceable model component in the recognition workflow.",
    "主力转写：为整段素材建立第一版字幕骨架。": "Primary transcription: builds the first subtitle backbone for the full media item.",
    "字幕时间轴：补足字幕片段、字词的起止时间。": "Subtitle timeline: refines clip and word start/end times.",
    "文字复核：用第二路识别结果发现文字和术语差异。": "Text review: uses a second recognition result to spot text and terminology differences.",
    "在线识别：作为可配置的云端转写或复核来源。": "Online recognition: a configurable cloud transcription or review source.",
    "模型用途": "Purpose",
    "适合场景": "Best for",
    "在 2ByteASR 中的角色": "Role in 2ByteASR",
    "运行、网络与隐私": "Runtime, network & privacy",
    "输入与输出": "Input & output",
    "主要优点": "Strengths",
    "主要限制": "Limitations",
    "速度与准确度倾向": "Speed & accuracy tendency",
    "来源与实现说明": "Source & implementation notes",
    "在线 API": "Online API",
    "本地模型": "Local model",
    # History
    "从现有字幕任务 JSON 报告汇总；详情按需展开，密钥不会显示。": "Summarized from existing subtitle-task JSON reports. Expand details when needed; keys are never shown.",
    "刷新记录": "Refresh records",
    "搜索素材、模型、AI 或状态": "Search media, model, AI or status",
    "还没有可显示的识别记录。\n字幕任务完成后，现有 JSON 报告会自动出现在这里。": "No recognition records yet.\nExisting JSON reports appear here automatically after a subtitle task finishes.",
    "查看详情": "View details",
    "完成时间": "Completed",
    "总耗时": "Total time",
    "素材时长": "Media length",
    "模型链路": "Model pipeline",
    "点击更换": "Click to change",
    "AI：未启用": "AI: off",
    "存在异常": "Has anomaly",
    "无异常": "No anomaly",
    "未记录": "Not recorded",
    "完成": "Completed",
    "进行中": "In progress",
    "异常": "Anomaly",
    "未知": "Unknown",
    "阶段": "Stage",
    "状态": "Status",
    "耗时": "Elapsed",
    "资源": "Resource",
    "字幕数量：": "Subtitle cues: ",
    "缓存命中：": "Cache hits: ",
    "缓存写入：": "Cache writes: ",
    "模型版本：": "Model versions: ",
    "输出路径：": "Output paths: ",
    "警告 / Error": "Warnings / errors",
    "显示原始 JSON（敏感信息已隐藏）": "Show raw JSON (sensitive values hidden)",
    "隐藏原始 JSON": "Hide raw JSON",
    "条任务记录": "task records",
    "条含警告或异常": "with warnings or anomalies",
    "个文件无法读取": "unreadable files",
    # Term library and smart term dialog
    "我的词库": "My term libraries",
    "新建": "New",
    "搜索词库": "Search term libraries",
    "添加术语": "Add term",
    "输入术语、别名或「A → B」纠错写法": "Enter a term, alias or an “A → B” correction",
    "智能建词": "Smart term building",
    "批量导入": "Bulk import",
    "已确认术语": "Confirmed terms",
    "删除所选": "Delete selected",
    "术语 / 纠错": "Term / correction",
    "分类": "Category",
    "来源": "Source",
    "操作": "Actions",
    "编辑": "Edit",
    "删除": "Delete",
    "没有已确认术语。可从上方添加，或使用智能建词。": "No confirmed terms yet. Add one above or use smart term building.",
    "本批字幕使用的词库": "Term libraries for this subtitle batch",
    "本批字幕同时使用选中的词库；关闭一个不会影响其它词库。": "This batch uses all selected term libraries. Removing one does not affect the others.",
    "当前词库已用于本批": "Current library is used in this batch",
    "从本批移除": "Remove from this batch",
    "加入本批": "Add to this batch",
    "智能建词": "Smart term building",
    "优先使用本地或公开资料；AI 只作为可选增强。": "Use local or public material first; AI is an optional enhancement.",
    "1 选择来源": "1 Choose source",
    "2 提取预览": "2 Preview extraction",
    "3 确认添加": "3 Confirm additions",
    "2ByteASR 官方词库": "2ByteASR official library",
    "本地已有内置参考，最快": "Built-in local references; fastest option",
    "暂无内置参考": "No built-in references",
    "未找到该游戏的官方词库包": "No official library package was found for this game",
    "独立词库": "stand-alone library",
    "Wiki / 网页": "Wiki / web",
    "输入 URL 或粘贴网页内容": "Enter a URL or paste page contents",
    "粘贴资料": "Paste material",
    "直接粘贴角色/技能文本": "Paste character / skill text directly",
    "刷新状态": "Refresh status",
    "会联网获取该页面": "This fetches the page online",
    "AI 增强（可选）": "AI enhancement (optional)",
    "AI 增强": "AI enhancement",
    "使用 AI 增强（分类 / 去重 / 别名建议）": "Use AI enhancement (classification / dedupe / alias suggestions)",
    "自动分类": "Auto-classify",
    "去重": "Deduplicate",
    "别名建议": "Alias suggestions",
    "结构化补全": "Structured completion",
    "用于候选分类、去重和别名建议；关闭后仍可继续使用基础提取。": "Classify, deduplicate and suggest aliases; basic extraction still works when off.",
    "尚未配置 AI 模型与密钥": "AI model and key are not configured",
    "前往配置": "Configure now",
    "发现 0 个候选": "Found 0 candidates",
    "全部分类": "All categories",
    "全部来源": "All sources",
    "全选": "Select all",
    "返回": "Back",
    "开始提取": "Start extraction",
    "添加 0 条到词库": "Add 0 to library",
    "已选择：2ByteASR 官方词库": "Selected: 2ByteASR official library",
    "已选择：": "Selected: ",
    # Categories and origins
    "角色": "Character",
    "物品": "Item",
    "方块": "Block",
    "阵营": "Faction",
    "地点": "Location",
    "模型": "Model",
    "人物": "Person",
    "事件": "Event",
    "其他": "Other",
    "游戏": "Game",
    "活动": "Event",
    "系列": "Series",
    "创作者": "Creator",
    "其它内容": "Other content",
    "尚未选择": "Not selected",
    "官方": "Official",
    "用户确认": "User confirmed",
    "手动": "Manual",
    "批量导入": "Bulk import",
    "AI 学习": "AI learning",
}

_TRANSLATIONS["en"].update(_REFINEMENT_EN)
_TRANSLATIONS["ja"].update(_REFINEMENT_EN)

_MODEL_EN_COPY: dict[str, str] = {
    "中文长音频 · 说话人区分": "Chinese long audio · speaker separation",
    "中文与方言 · 可独立生成字幕": "Chinese & dialects · can generate subtitles independently",
    "多语言 · 词汇与文字复核参考": "Multilingual · vocabulary and text-review reference",
    "无需下载 · 配置密钥后使用": "No download · use after configuring a key",
    "Whisper 云端加速 · OpenAI 转写协议": "Cloud-accelerated Whisper · OpenAI transcription protocol",
    "通用多语言 · 支持上下文提示": "General multilingual · supports context prompts",
    "自定义模型、地址与密钥": "Custom model, URL and key",
    "中文/粤语/英语/日语/韩语 · CPU 也可运行": "Chinese / Cantonese / English / Japanese / Korean · CPU capable",
    "中文长音频 · 支持热词": "Chinese long audio · hot-word support",
    "多语言 · 通用内容": "Multilingual · general content",
    "11 种语言 · 字/词级强制对齐": "11 languages · character / word forced alignment",
    "多语言与中文方言 · LLM 驱动": "Multilingual & Chinese dialects · LLM driven",
    "多人视频优先，兼顾说话人区分。": "Best for multi-speaker video, with speaker separation.",
    "时间轴精细，适合搭配 MOSS。": "Fine timeline detail; pairs well with MOSS.",
    "文字准确度优先。": "Prioritizes text accuracy.",
    "轻量本地，CPU 也能跑。": "Lightweight local option; runs on CPU too.",
    "中文时间轴，适合轻量机器。": "Chinese timeline option for lighter hardware.",
    "多语言通用。": "General-purpose multilingual option.",
    "中文方言与多语种复核。": "Chinese dialect and multilingual review.",
    "按已有文字对齐时间轴。": "Aligns a timeline from existing text.",
    "免下载，需联网和 Key。": "No download; requires network and a key.",
    "云端加速，需 Groq Key。": "Cloud acceleration; requires a Groq key.",
    "通用云转写，需 OpenAI Key。": "General cloud transcription; requires an OpenAI key.",
    "连接自备的兼容转写服务。": "Connect your own compatible transcription service.",
    "本地 · NVIDIA CUDA": "Local · NVIDIA CUDA",
    "本地 · ModelScope / FunASR": "Local · ModelScope / FunASR",
    "本地 · ModelScope / Hugging Face": "Local · ModelScope / Hugging Face",
    "本地": "Local",
    "在线 · 按量计费": "Online · usage billed",
    "在线 · 需 Groq API Key": "Online · Groq API key required",
    "在线 · 需 OpenAI API Key": "Online · OpenAI API key required",
    "在线或自托管 · OpenAI 音频协议": "Online or self-hosted · OpenAI audio protocol",
    "约 0.9 GB": "≈ 0.9 GB",
    "约 1.0 GB": "≈ 1.0 GB",
    "约 1.6 GB": "≈ 1.6 GB",
    "约 1.7 GB": "≈ 1.7 GB",
    "约 1.8 GB": "≈ 1.8 GB",
    "约 2.4 GB": "≈ 2.4 GB",
    "约 4.4 GB": "≈ 4.4 GB",
    "约 4.7 GB": "≈ 4.7 GB",
    "安装约 0.9 GB": "Install ≈ 0.9 GB",
    "安装约 1.0 GB": "Install ≈ 1.0 GB",
    "安装约 1.6 GB": "Install ≈ 1.6 GB",
    "安装约 1.7 GB": "Install ≈ 1.7 GB",
    "安装约 1.8 GB": "Install ≈ 1.8 GB",
    "安装约 2.4 GB": "Install ≈ 2.4 GB",
    "安装约 4.4 GB": "Install ≈ 4.4 GB",
    "安装约 4.7 GB": "Install ≈ 4.7 GB",
    "不占本地空间": "No local storage",
    "取决于服务商": "Depends on provider",
    "适合中文长视频与多人内容，作为第一遍骨架保留完整语义，并提供稳定的说话人区分。": "For Chinese long-form and multi-speaker content. It keeps a complete first-pass transcript and stable speaker separation.",
    "负责字级首尾边界，也可以单独生成中文与方言字幕。与 MOSS 组合时能明显改善时间轴。": "Handles fine word boundaries and can generate Chinese and dialect subtitles by itself. It improves timelines when paired with MOSS.",
    "本地版通常比在线版更准确，会给每个时间片段增加独立文字与词汇证据，但需要下载并占用显存。": "The local version is usually more accurate than an API and adds independent text evidence per segment, but needs a download and GPU memory.",
    "无需安装本地模型，适合希望快速开始的用户；需要联网、账户额度与自行配置 API Key。": "No local model required. Good for getting started quickly, but needs a network connection, account quota and your own API key.",
    "使用 Groq 的 Whisper large-v3-turbo 转写接口，适合境外网络或已有 Groq 额度的用户。": "Uses Groq's Whisper large-v3-turbo transcription API. Good for users with overseas access or an existing Groq quota.",
    "使用 OpenAI 音频转写接口作为独立文字复核来源，适合已有 OpenAI API 的用户。": "Uses OpenAI's audio transcription API as an independent text-review source for users with an existing OpenAI API account.",
    "可连接实现 /v1/audio/transcriptions 的第三方或自托管服务；模型名、URL 与 Key 均可配置。": "Connect a third-party or self-hosted service that implements /v1/audio/transcriptions; model name, URL and key are configurable.",
    "非自回归多语言模型，支持情感与音频事件识别；现在可作为本地文字复核证据。作为独立主力时暂不提供 MOSS 的多人区分。": "A non-autoregressive multilingual model with emotion and audio-event support. It currently provides local text-review evidence, but not MOSS-style speaker separation as a primary model.",
    "FunASR 中文非自回归模型，可组合 VAD、标点和热词；现在可替换 FireRed 提供中文时间戳。独立主力转写仍在适配。": "A FunASR Chinese non-autoregressive model that can combine VAD, punctuation and hot words. It can replace FireRed for Chinese timestamps; standalone primary transcription is still being integrated.",
    "通用多语言模型，现在可替换 Qwen 提供独立文字复核证据；作为主力转写时暂不提供 MOSS 的多人说话人骨架。": "A general multilingual model that can replace Qwen for independent text-review evidence. It does not provide MOSS-style multi-speaker structure as a primary model.",
    "Qwen 官方强制对齐模型，可根据 MOSS 已有文字生成字级或词级时间戳；可直接替换 FireRed 作为多语种时间轴后端。": "Qwen's official forced aligner generates character- or word-level timestamps from existing MOSS text and can replace FireRed as a multilingual timeline backend.",
    "FunAudioLLM 的多语言识别模型，覆盖中文方言与多语种；现在可作为独立文字复核证据，主力多人骨架仍在适配。": "A FunAudioLLM multilingual recognizer covering Chinese dialects and other languages. It currently provides independent text-review evidence; primary multi-speaker structure is still being integrated.",
}
_TRANSLATIONS["en"].update(_MODEL_EN_COPY)
_TRANSLATIONS["ja"].update(_MODEL_EN_COPY)

_P13_EN_COPY = {
    "主力转写": "Primary transcription",
    "字幕时间轴": "Subtitle timeline",
    "文字复核": "Text review",
    "点击更换": "Click to change",
    "无可比公开数值": "No comparable public value",
    "待本机实测": "Awaiting local benchmark",
    "官方数据不可直接横比": "Not directly comparable",
    "官方指标": "Official metric",
    "官方测试集": "Official dataset",
    "没有满足同角色、同数据集、同指标、同硬件与同 Runtime 的官方数据。": "No official results share the same role, dataset, metric, hardware, runtime and batch conditions.",
    "同角色可比模型中的相对指数：{score} / 100": "Relative index among comparable models in this role: {score} / 100",
    "仅展示可追溯官方证据；不同数据集、指标和硬件不换算成统一分数。": "Shows traceable official evidence only. Different datasets, metrics and hardware are not converted into one score.",
    "开发者": "Developer",
    "参数量": "Parameters",
    "支持语言": "Languages",
    "模型类型": "Model type",
    "在线 ASR": "Hosted ASR",
    "本地 ASR": "Local ASR",
    "ASR · 说话人": "ASR · Speakers",
    "ASR · 时间轴": "ASR · Timeline",
    "ASR · 复核": "ASR · Review",
    "支持语言与方言": "Languages and dialects",
    "语言摘要": "Summary",
    "语言列表": "Languages",
    "方言与口音": "Dialects and accents",
    "代码切换": "Code-switching",
    "歌唱支持": "Singing support",
    "枚举状态": "Enumeration",
    "官方已完整枚举": "Fully enumerated by the official source",
    "官方仅提供摘要或未完整枚举": "Summary only or not fully enumerated",
    "基础信息": "Technical facts",
    "在 2ByteASR 中的职责": "Role in 2ByteASR",
    "核心能力": "Main capabilities",
    "官方 Benchmark": "Official benchmarks",
    "Benchmark 测试条件": "Benchmark conditions",
    "技术原理": "Technical details",
    "优势": "Strengths",
    "局限": "Limitations",
    "硬件 / Runtime": "Hardware / Runtime",
    "2ByteASR 评价": "2ByteASR evaluation",
    "官方资源": "Official resources",
    "推荐理由": "Recommendation",
    "架构": "Architecture",
    "支持方言": "Dialects",
    "官方 Runtime": "Official runtime",
    "评测口径": "Evaluation setup",
    "硬件": "Hardware",
    "指标方向": "Metric direction",
    "资料版本": "Source version",
    "官方未提供可直接比较的公开数值。": "No directly comparable public value is available.",
    "官方未单独提供可核对的测试条件。": "No independently verifiable test conditions were published.",
    "术语库说明": "About term libraries",
    "内置/受保护游戏不可删除": "Built-in and protected games cannot be deleted",
    "删除当前游戏及其术语": "Delete the current game and its terms",
    "请选择游戏 / 内容": "Select a game or content item",
    "加载中…": "Loading...",
    "0 条官方": "0 official",
}
_P13_EXTRA_EN = {
    "  字幕生成流程  ": "  Subtitle workflow  ",
    "保存": "Save",
    "本地图鉴候选 + 联网复核，提高游戏专名识别准确度；PVP 等内容建议开启。": "Local glossary candidates plus online review improve game-name recognition; recommended for PVP content.",
    "MOSS 仍是长视频与多人内容的推荐主力；其它主力模型当前按单说话人输出，适合单人、轻量或多语种素材。本地 Qwen 通常识别更准确，会为每个时间片段增加一份独立文字与词汇证据；API 可选阿里百炼、Groq、OpenAI 或自定义兼容服务，更快且不占本地显存，但需要对应服务的 Key，识别精度和国内可访问性取决于服务商。两者都只提供文字复核；选择字幕时间轴后输出 SRT，关闭时只输出 TXT。": "MOSS remains the recommended primary model for long and multi-speaker video. Other primary options suit solo, lightweight or multilingual material. Local Qwen adds independent text evidence. Hosted services avoid local VRAM use but require a provider key. Review models add text evidence only; enabling a timeline produces SRT, otherwise the task produces TXT only.",
    "• API：通过服务商在线转写音频（OpenAI 兼容或 DashScope 协议）。\n• 去哪里申请：各服务商控制台创建 Key（阿里百炼 / Groq / OpenAI 等）。\n• 是否收费：按服务商计费（通常按音频时长或 token）。\n• 是否需要联网：需要联网；识别时把音频发往服务商。\n• Key 存在哪里：本机 Windows DPAPI 加密存储（secrets.dat），不会明文。": "• API: Transcribes audio through an OpenAI-compatible or DashScope provider.\n• Get a key from the provider console.\n• Billing depends on the provider.\n• A network connection is required and audio is sent to the provider.\n• Keys are encrypted locally with Windows DPAPI in secrets.dat.",
    "粘贴角色名 / 技能名 / 物品名等，每行一个；\n支持「角色：A、B」分节，或「名称（类别）」；": "Paste character, skill or item names, one per line.\nSections such as Character: A, B and Name (category) are supported.",
    "粘贴角色名 / 技能名 / 物品名等，每行一个；\n支持「角色：A、B」分节，或「名称（类别）」。": "Paste character, skill or item names, one per line.\nSections such as Character: A, B and Name (category) are supported.",
    "成功 1 个 · 失败 0 个 · 取消 0 个 · 总耗时 168.4 秒": "1 succeeded · 0 failed · 0 cancelled · 168.4 seconds total",
    "2ByteASR · 智能游戏字幕工作台": "2ByteASR · Game subtitle workbench",
    "字幕生成流程": "Subtitle workflow",
    "首次使用设置 - 2ByteASR": "First-time setup - 2ByteASR",
    "先选择一套字幕识别组合": "Choose a subtitle recognition setup",
    "随时可以在模型工坊替换。这里不会偷偷下载任何模型。": "You can change it later in Model Workshop. No model is downloaded without confirmation.",
    "① 先选择一种使用方式": "1 Choose how to run",
    "选中的方案会用绿色边框标出；下方仍可逐项调整模型。": "The selected setup has a green border. You can still adjust each model below.",
    "模型可断点续传，缺少时会在开始任务前明确提示。": "Downloads can resume, and missing models are reported before a task starts.",
    "只保存，暂不下载": "Save without downloading",
    "确认组合并一键安装": "Confirm setup and install",
    "松开鼠标即可添加视频或音频 · 支持多选": "Drop to add video or audio · Multiple files supported",
    "2ByteASR｜智能游戏字幕工作台": "2ByteASR | Game subtitle workbench",
    "与字幕识别主页共用同一套供应商、模型、Base URL、密钥和开关配置。": "Uses the same provider, model, Base URL, key and switches as the recognition page.",
    "统一管理复核轨、主播人数、缓存刷新和已有字幕覆盖策略。": "Manage review tracks, speaker count, cache refresh and subtitle overwrite policy.",
    "正在检查…": "Checking...", "检查更新失败": "Update check failed",
    "暂时无法连接更新服务器。": "The update server is temporarily unavailable.",
    "下载更新 0%": "Download update 0%", "正在重启…": "Restarting...",
    "本批字幕词库": "Term libraries for this batch", "当前未启用词库": "No term library enabled",
    "术语增强 OFF": "Glossary OFF", "术语增强 ON": "Glossary ON",
    "未找到匹配词库": "No matching term library", "管理术语库": "Manage term libraries",
    "自定义方案": "Custom plan",
    "启用后用于专名、角色名与错词修正": "Used for names and corrections when enabled",
    "+ 添加词库": "+ Add term library", "获取模型": "Fetch models",
    "调用该服务的 /v1/models 自动列出可用模型": "List models from the service's /v1/models endpoint",
    "API 帮助 · 悬停或点击查看简要说明": "API help · Hover or click for a summary",
    "默认关闭；复核轨保存到项目 review_tracks/": "Off by default; review tracks are saved under review_tracks/",
    "完成并返回主菜单": "Finish and return", "查看完整教程": "View full guide",
    "服务商文档": "Provider documentation", "ASR API 设置 · 完整说明": "ASR API setup · Full guide",
    "正在获取模型列表…": "Fetching model list...", "配置在线 ASR API": "Configure hosted ASR API",
    "在线识别会使用所选服务商；本地模型组合不需要 Key。\n保存后密钥使用 Windows DPAPI 加密。": "Hosted recognition uses the selected provider; local setups do not need a key.\nSaved keys are encrypted with Windows DPAPI.",
    "已从本批词库移除": "Removed from this batch",
    "有未保存的识别后端修改": "Recognition backend changes are not saved",
    "当前模型组合需要 NVIDIA CUDA GPU": "The current model setup requires an NVIDIA CUDA GPU",
    "搜索词库…": "Search term libraries...", "确定": "Confirm",
    "让角色名、技能和游戏专名更容易识别正确。": "Improve recognition of character names, skills and game-specific terms.",
    "已确认/学习映射会参与纠错；内置词库只提供弱候选，不会仅凭名字相似强制改字。": "Confirmed mappings participate in correction. Built-in terms remain weak candidates.",
    "搜索术语": "Search terms", "输入游戏 / 内容名称": "Enter a game or content name",
    "创建该游戏 / 内容的术语库": "Create a term library for this game or content",
    "搜索术语、错词、正确写法或来源…": "Search terms, misspellings, corrections or sources...",
    "新建游戏 / 内容词库": "Create game or content library", "搜索我的词库": "Search my term libraries",
    "搜索游戏…": "Search games...", "官方词库已同步": "Official term libraries synced",
    "请选择游戏": "Select a game", "专名，或 错词 → 正确词": "Proper name, or misspelling → correction",
    "搜索当前词库": "Search current library", "还没有已确认术语": "No confirmed terms yet",
    "可以在上方添加，或使用「智能建词」提取。": "Add one above or extract terms with Smart term building.",
    "内置参考": "Built-in references", "内置词库只提供弱候选，点击展开查看": "Built-in terms are weak candidates; click to expand",
    "删除所选术语": "Delete selected terms", "用于本批字幕": "Use for this batch",
    "编辑术语": "Edit term", "每行一条。只写“角色名”表示确认正确写法；也可写“常见错词 → 正确词”。": "One entry per line. A name confirms its spelling; misspelling → correction is also supported.",
    "芙宁娜\n水神 → 芙宁娜\n星见雅": "Furina\nHydro Archon → Furina\nHoshimi Miyabi",
    "导入": "Import", "●  官方词库已同步": "●  Official term libraries synced",
    "正在载入术语库…": "Loading term library...",
    "输入 Wiki / 网页 URL（如 wiki.biligame.com/…）": "Enter a Wiki or web URL",
    "正在提取…": "Extracting...", "AI 增强不可用": "AI enhancement unavailable",
    "保存并打开模型工坊": "Save and open Model Workshop",
    "这套组合不强制要求 NVIDIA CUDA，可在 CPU 或在线模式下开始。": "This setup can start on CPU or with a hosted model.",
    "原配置中的本地模型尚未安装，已自动切换到可用选项": "An unavailable local model was replaced with an available option.",
    "请先填写 API 地址后再获取模型列表。": "Enter the API URL before fetching models.",
    "服务未返回模型列表，可直接手动填写。": "The service returned no model list; enter one manually.",
    "点击移出本批词库": "Click to remove from this batch", "已配置，可增强": "Configured; enhancement available",
    "尚未配置 AI 模型与密钥（未配置 API）": "AI model and key are not configured (API missing)",
    "密钥已保存（此服务商）": "Key saved for this provider", "保存并配置在线模型": "Save and configure hosted model",
    "管理本批词库": "Manage batch libraries", "请先选择主力模型": "Choose a primary model first",
    "当前没有可运行的主力转写模型。": "No runnable primary transcription model is selected.",
    "所选模型尚未下载完整": "The selected model is not fully downloaded",
    "当前组合不能开始运行：": "The current setup cannot start:",
    "修改后的术语已存在或内容为空": "The edited term already exists or is empty",
    "把模型文件移入可恢复的 model_trash 目录": "Move model files to the recoverable model_trash folder",
    "窗口会一直保留；可断点续传，不需要重新安装 2ByteASR。": "This window remains available. Downloads can resume without reinstalling.",
    "选择下载源后，点击“开始下载”。": "Choose a source, then click Start download.",
    "开始下载": "Start download", "关闭窗口（后台继续）": "Close window (continue in background)",
    "暂停下载": "Pause download", "正在准备下载来源…": "Preparing download sources...",
    "正在下载…": "Downloading...", "继续重试": "Retry",
    "已安装 0 · 未安装 0": "0 installed · 0 not installed", "全部": "All",
    "★ 2ByteASR 推荐": "★ 2ByteASR recommended",
    "GitHub / 官方仓库": "GitHub / official repository",
    "2ByteASR 词库": "2ByteASR library",
    "网页资料": "Web material",
    "技能": "Skill",
    "武器/装备": "Weapon / equipment",
    "怪物/Boss": "Enemy / Boss",
    "机制": "Mechanic",
    "任务": "Quest",
    "常用词": "Common term",
    "其它": "Other",
    "取消使用": "Stop using",
    "校验并修复": "Verify and repair",
    "中文长音频与说话人区分，适合作为第一阶段主力转写。": "Chinese long-form audio and speaker separation make it suitable for first-stage primary transcription.",
    "字级时间轴精度适合作为第二阶段字幕时间轴。": "Word-level timing makes it suitable for the second-stage subtitle timeline.",
    "多语言与专名复核适合作为第三阶段文字复核。": "Multilingual and proper-name evidence make it suitable for third-stage text review.",
    "适合当前 2ByteASR 工作流角色。": "Suitable for this role in the 2ByteASR workflow.",
    "下载完成，正在校验 SHA-256 与固定版本…": "Download complete; verifying SHA-256 and pinned revision...",
    "正在校验模型文件完整性…": "Verifying model files...",
}
_P53_EN = {
    "字幕文本工具": "Subtitle text tools",
    "查找 / 替换": "Find / Replace",
    "文本整理": "Text tidy",
    "AI 清理": "AI cleanup",
    "预览": "Preview",
    "应用所选预览": "Apply checked preview",
    "当前字幕": "Current cue",
    "选中字幕": "Selected cues",
    "当前说话人": "Current speaker",
    "当前轨道": "Current track",
    "当前时间范围": "Current time range",
    "全工程": "Whole project",
    "区分大小写": "Match case",
    "全词匹配": "Whole word",
    "正则表达式": "Regular expression",
    "仅正文": "Body text only",
    "不修改锁定字幕": "Skip locked cues",
    "标点统一": "Punctuation",
    "不处理": "Leave unchanged",
    "中文标点": "Chinese punctuation",
    "英文标点": "English punctuation",
    "全角 / 半角（半角化）": "Fullwidth / halfwidth (to halfwidth)",
    "空白整理（去多余空格 / 合并连续空格 / 去首尾空格）": "Whitespace (trim, collapse, strip)",
    "停顿整理": "Pause tidy",
    "口语轻停顿 → 空格": "Light spoken pauses → space",
    "长停顿 → 保留标点": "Long pauses → keep punctuation",
    "术语标准化（词库 canonical form）": "Term standardization (glossary canonical form)",
    "AI 只建议文本清理，不会偷偷改字幕意思。每条都可接受或拒绝。":
        "AI only suggests text cleanup and will not silently change meaning. Accept or reject each line.",
    "生成 AI 预览": "Generate AI preview",
    "接受此条": "Accept this",
    "拒绝此条": "Reject this",
    "全部接受": "Accept all",
    "全部拒绝": "Reject all",
    "清理口癖": "Remove filler words",
    "删除无意义重复": "Remove pointless repeats",
    "修正语气词": "Fix particles",
    "优化断句": "Improve segmentation",
    "调整停顿": "Adjust pauses",
    "术语纠正": "Term correction",
    "找到": "Found",
    "准备工程": "Prepare project",
    "准备字幕": "Prepare subtitles",
    "高级样式": "Advanced style",
    "高级样式渲染": "Advanced style render",
    "视频编码": "Video encode",
    "封装文件": "Mux file",
    "正在准备高级字幕渲染…": "Preparing advanced subtitle render…",
    "正在解析工程并检查输入文件…": "Parsing the project and checking inputs…",
    "正在准备 Native ASS 字幕烧录…": "Preparing Native ASS burn-in…",
    "正在初始化编码器…": "Initializing encoder…",
    "正在编码视频…": "Encoding video…",
    "正在封装文件…": "Muxing file…",
    "封装完成": "Mux complete",
    "正在准备…": "Preparing…",
    "打开视频": "Open video",
    "打开文件夹": "Open folder",
    "重新导出": "Export again",
    "← 返回优兔泊": "← Back to 优兔泊",
    "← 返回字幕识别主页": "← Back to recognition home",
    "返回字幕识别主页": "Back to recognition home",
    "压制完成": "Export complete",
    "优兔泊": "优兔泊",
    "2ByteASR 正在压制字幕视频": "2ByteASR is burning subtitles",
    "安全取消": "Cancel safely",
    "当前步骤": "Current step",
    "等待": "Waiting",
    "运行中": "Running",
    "完成": "Done",
    "字幕工作台": "Subtitle Studio",
    "设置": "Settings",
    "高级设置": "Advanced settings",
    "当前方案": "Current plan",
    "未选择（当前自定义）": "Not selected (custom)",
    "自定义方案": "Custom plan",
    "优选目标": "Priority",
    "质量优先（推荐）": "Quality first (recommended)",
    "详情": "Details",
    "点击更换": "Click to change",
    "本地": "Local",
    "当前内容": "Current content",
    "识别方案": "Recognition plan",
    "三个角色协作，可点击任一模型卡进行更换": "Three roles work together. Click any model card to change it.",
    "词库": "Term library",
    "已配置": "Configured",
    "未验证": "Unverified",
    "已就绪": "Ready",
    "运行详情": "Run details",
    "查找": "Find",
    "替换": "Replace",
    "范围": "Scope",
    "替换下一个": "Replace next",
    "关闭": "Close",
    "导入工程": "Import project",
    "新建工程": "New project",
    "继续创作": "Continue",
    "最近编辑": "Recently edited",
    "最近工程": "Recent projects",
    "查看详情": "View details",
    "可继续": "Ready to continue",
    "素材缺失": "Media missing",
}
_P53_JA = {
    "字幕文本工具": "字幕テキストツール",
    "查找 / 替换": "検索 / 置換",
    "文本整理": "テキスト整理",
    "AI 清理": "AI クリーンアップ",
    "预览": "プレビュー",
    "应用所选预览": "チェックした項目を適用",
    "当前字幕": "現在の字幕",
    "选中字幕": "選択した字幕",
    "当前说话人": "現在の話者",
    "当前轨道": "現在のトラック",
    "当前时间范围": "現在の時間範囲",
    "全工程": "プロジェクト全体",
    "区分大小写": "大文字と小文字を区別",
    "全词匹配": "単語単位",
    "正则表达式": "正規表現",
    "仅正文": "本文のみ",
    "不修改锁定字幕": "ロック済み字幕を変更しない",
    "标点统一": "句読点",
    "不处理": "変更しない",
    "中文标点": "中国語句読点",
    "英文标点": "英語句読点",
    "全角 / 半角（半角化）": "全角 / 半角（半角へ）",
    "空白整理（去多余空格 / 合并连续空格 / 去首尾空格）": "空白整理（余分な空白を削除）",
    "停顿整理": "ポーズ整理",
    "口语轻停顿 → 空格": "短い口語ポーズ → 空白",
    "长停顿 → 保留标点": "長いポーズ → 句読点を残す",
    "术语标准化（词库 canonical form）": "用語の正規化",
    "AI 只建议文本清理，不会偷偷改字幕意思。每条都可接受或拒绝。":
        "AI はテキスト整理だけを提案し、意味は黙って変えません。行ごとに承認できます。",
    "生成 AI 预览": "AI プレビューを生成",
    "接受此条": "この項目を承認",
    "拒绝此条": "この項目を拒否",
    "全部接受": "すべて承認",
    "全部拒绝": "すべて拒否",
    "清理口癖": "口癖を削除",
    "删除无意义重复": "無意味な繰り返しを削除",
    "修正语气词": "語気詞を修正",
    "优化断句": "改行を最適化",
    "调整停顿": "ポーズを調整",
    "术语纠正": "用語を修正",
    "准备工程": "プロジェクト準備",
    "准备字幕": "字幕準備",
    "高级样式": "高度なスタイル",
    "高级样式渲染": "高度なスタイル描画",
    "视频编码": "映像エンコード",
    "封装文件": "ファイル多重化",
    "正在准备高级字幕渲染…": "高度な字幕描画を準備しています…",
    "正在解析工程并检查输入文件…": "プロジェクトを解析し入力を確認しています…",
    "正在初始化编码器…": "エンコーダーを初期化しています…",
    "正在编码视频…": "映像をエンコードしています…",
    "正在封装文件…": "ファイルを多重化しています…",
    "封装完成": "多重化完了",
    "正在准备…": "準備中…",
    "打开视频": "動画を開く",
    "打开文件夹": "フォルダーを開く",
    "重新导出": "再書き出し",
    "← 返回优兔泊": "← 优兔泊に戻る",
    "← 返回字幕识别主页": "← 認識ホームに戻る",
    "压制完成": "書き出し完了",
    "优兔泊": "优兔泊",
    "2ByteASR 正在压制字幕视频": "2ByteASR は字幕を焼き込んでいます",
    "安全取消": "安全にキャンセル",
    "当前步骤": "現在のステップ",
    "等待": "待機",
    "运行中": "実行中",
    "完成": "完了",
    "字幕工作台": "字幕スタジオ",
    "设置": "設定",
    "高级设置": "詳細設定",
    "当前方案": "現在の構成",
    "未选择（当前自定义）": "未選択（カスタム）",
    "自定义方案": "カスタム構成",
    "术语增强 OFF": "用語強化 OFF",
    "未找到匹配词库": "一致する用語集がありません",
    "管理术语库": "用語集を管理",
    "优选目标": "優先目標",
    "质量优先（推荐）": "品質優先（推奨）",
    "详情": "詳細",
    "点击更换": "クリックして変更",
    "本地": "ローカル",
    "当前内容": "現在の内容",
    "识别方案": "認識プラン",
    "三个角色协作，可点击任一模型卡进行更换": "3つの役割が連携します。カードをクリックして変更できます。",
    "词库": "用語ライブラリ",
    "已配置": "設定済み",
    "未验证": "未検証",
    "已就绪": "準備完了",
    "运行详情": "実行の詳細",
    "查找": "検索",
    "替换": "置換",
    "范围": "範囲",
    "替换下一个": "次を置換",
    "关闭": "閉じる",
    "导入工程": "プロジェクトを読み込む",
    "新建工程": "新規プロジェクト",
    "继续创作": "続ける",
    "最近编辑": "最近の編集",
    "最近工程": "最近のプロジェクト",
    "查看详情": "詳細を見る",
    "可继续": "続行可能",
    "素材缺失": "メディアなし",
}
_STUDIO_BRAND_EN = {
    "优兔泊": "优兔泊",
    "创作工程库": "Project library",
    "工程库": "Library",
    "继续字幕编辑": "Continue subtitle editing",
    "打开已有工程，继续编辑字幕。": "Open a project and continue editing subtitles.",
    "返回上一层": "Back",
    "返回优兔泊": "Back to 优兔泊",
    "返回优兔泊工程库": "优兔泊 project library",
    "优兔泊工程库": "优兔泊 project library",
    "返回字幕识别": "Back to recognition",
    "返回工程库": "Back to library",
    "导出预设": "Export preset",
    "保存预设": "Save preset",
    "另存为": "Save as",
    "删除自定义预设": "Delete custom preset",
    "推荐": "Recommended",
    "快速导出": "Fast export",
    "高质量": "High quality",
    "小体积": "Small file",
    "AV1 高压缩": "AV1 compact",
    "自定义": "Custom",
}
_TRANSLATIONS["en"].update(_P13_EN_COPY)
_TRANSLATIONS["en"].update(_P13_EXTRA_EN)
_TRANSLATIONS["en"].update(_STUDIO_BRAND_EN)
_TRANSLATIONS["en"].update(_P53_EN)
_TRANSLATIONS["en"].update({
    "剪辑助手": "Clip assistant",
    "AI 剪辑助手": "AI clip assistant",
    "分析录播": "Analyze recording",
    "导入弹幕 XML": "Import danmaku XML",
    "生成剪辑": "Generate edit",
    "返回完整录播": "Restore full recording",
    "加入剪辑": "Add to edit",
    "剪辑候选": "Clip candidates",
    "剪辑候选箱": "Highlight bin",
    "将 I / O 加入剪辑候选": "Add I / O to bin",
    "字幕 + 弹幕": "Subtitles + danmaku",
    "仅字幕": "Subtitles only",
    "仅弹幕 XML": "Danmaku XML only",
    "视频": "Video",
    "视频 🔒": "Video 🔒",
    "预览": "Preview",
    "忽略": "Ignore",
    "设置入点": "Mark In",
    "设置出点": "Mark Out",
    "添加时间轴标记": "Add marker",
    "分析方式": "Analysis mode",
    "候选数量": "Candidate count",
    "建议长度 秒": "Suggested length (sec)",
    "录播爆点候选 / 剪辑助手": "Highlight candidates / clip assistant",
    "视频轨已锁定，仅编辑字幕": "Video track locked — subtitles only",
    "分析": "Analyze",
    "数据": "Data",
    "建议长度": "Suggested length",
    "正在分析…": "Analyzing…",
    "尚未打开工程": "No project open",
})
_TRANSLATIONS["ja"].update(_P13_EN_COPY)
_TRANSLATIONS["ja"].update(_P13_EXTRA_EN)
_TRANSLATIONS["ja"].update(_P53_JA)
_TRANSLATIONS["ja"].update({
    "优兔泊": "优兔泊",
    "创作工程库": "プロジェクトライブラリ",
    "工程库": "ライブラリ",
    "继续字幕编辑": "字幕編集を続ける",
    "打开已有工程，继续编辑字幕。": "既存プロジェクトを開いて字幕編集を続ける。",
    "返回上一层": "戻る",
    "返回优兔泊": "优兔泊に戻る",
    "优兔泊工程库": "优兔泊プロジェクトライブラリ",
    "返回字幕识别": "認識画面に戻る",
    "返回工程库": "ライブラリに戻る",
    "导出预设": "書き出しプリセット",
    "保存预设": "プリセットを保存",
    "另存为": "名前を付けて保存",
    "删除自定义预设": "カスタムプリセットを削除",
})

# 2026-09-19 i18n 补齐轮：618 条静态界面缺口（scripts/harvest_i18n_gaps.py 收集，
# scripts/merge_i18n_round.py 合并生成）+ 本轮新增文案（方案独立/就绪门/保存状态）。
from twobyteasr.i18n_round_20260919 import ROUND_2026_09_19

for _round_key, _round_pair in ROUND_2026_09_19.items():
    _TRANSLATIONS["en"][_round_key] = _round_pair["en"]
    _TRANSLATIONS["ja"][_round_key] = _round_pair["ja"]

# 旧表中 496 条 ja 值是英文兜底（setdefault 回填机制），本轮补真日文。
from twobyteasr.i18n_round_20260919_ja import JA_FALLBACK_FIX_2026_09_19

for _ja_key, _ja_value in JA_FALLBACK_FIX_2026_09_19.items():
    _TRANSLATIONS["ja"][_ja_key] = _ja_value

# zh/en is the supported, fully reviewed language pair.  Keep Japanese's
# resource shape identical so future source keys never silently fall through
# to Chinese; untranslated refinement keys use the English fallback above.
for _translation_key, _translation_value in _TRANSLATIONS["en"].items():
    _TRANSLATIONS["ja"].setdefault(_translation_key, _translation_value)

# Every known Chinese source string, for capture decisions.
for _language, _strings in {
    "en": {"保存结果":"Save results", "工程与报告":"Project and reports",
        "完成，有需复核项":"Finished · review needed",
        "字幕已生成，部分校对待完成":"Subtitles ready · proofreading incomplete",
        "成功 {success} 个 · 失败 {failure} 个 · 取消 {cancel} 个 · 总耗时 {elapsed} 秒":"Succeeded {success} · Failed {failure} · Cancelled {cancel} · Total {elapsed} s",
        "共 {total} 条字幕 · 建议检查 {review} 条 · 高风险 {risk} 条":"{total} subtitles · {review} to review · {risk} high risk",
        "时间轴 {duration} 秒 · {count} 条字幕 · 耗时 {elapsed} 秒":"Timeline {duration} s · {count} subtitles · Elapsed {elapsed} s",
        "说话人：使用转写接口结果（缺失或跨请求身份待确认）":"Speakers: transcription API (unassigned and cross-request identities need review)",
        "说话人：MOSS · API 提供文字（额外运行完整 MOSS）":"Speakers: MOSS; API text (additional full MOSS run)"},
    "ja": {"保存结果":"結果を保存", "工程与报告":"プロジェクトとレポート",
        "完成，有需复核项":"完了・確認が必要です",
        "字幕已生成，部分校对待完成":"字幕を生成しました・校正が一部未完了",
        "成功 {success} 个 · 失败 {failure} 个 · 取消 {cancel} 个 · 总耗时 {elapsed} 秒":"成功 {success} 件 · 失敗 {failure} 件 · キャンセル {cancel} 件 · 合計 {elapsed} 秒",
        "共 {total} 条字幕 · 建议检查 {review} 条 · 高风险 {risk} 条":"字幕 {total} 件 · 要確認 {review} 件 · 高リスク {risk} 件",
        "时间轴 {duration} 秒 · {count} 条字幕 · 耗时 {elapsed} 秒":"タイムライン {duration} 秒 · 字幕 {count} 件 · 処理時間 {elapsed} 秒",
        "说话人：使用转写接口结果（缺失或跨请求身份待确认）":"話者：転写 API（未判定・リクエスト間の識別は要確認）",
        "说话人：MOSS · API 提供文字（额外运行完整 MOSS）":"話者：MOSS、文字：API（完全な MOSS 処理を追加実行）"},
}.items():
    _TRANSLATIONS[_language].update(_strings)
_KNOWN_KEYS = frozenset().union(*(table.keys() for table in _TRANSLATIONS.values()))

# Captured originals per widget id: {id(widget): (head, body, tail)}
_originals: dict[int, tuple[str, str, str]] = {}
_original_tips: dict[int, tuple[str, str, str]] = {}
_original_placeholders: dict[int, tuple[str, str, str]] = {}
_original_items: dict[int, list[str]] = {}
_original_table_headers: dict[int, list[str]] = {}
_original_table_cells: dict[tuple[int, int, int], str] = {}

# QObject/Python addresses are recycled when dialogs repeatedly open/close.
# A lifetime token prevents a new Save/X/label inheriting unrelated old text.
import itertools
_widget_tokens = itertools.count(1)


def _widget_token(widget):
    value = getattr(widget, '_translation_lifetime_token', None)
    if value is None:
        value = next(_widget_tokens)
        widget._translation_lifetime_token = value
        def clear(*args):
            for mapping in (_originals, _original_tips, _original_placeholders,
                            _original_items, _original_table_headers):
                mapping.pop(value, None)
            for key in tuple(_original_table_cells):
                if key[0] == value:
                    _original_table_cells.pop(key, None)
        widget.destroyed.connect(clear)
    return value


_CURRENT_LANGUAGE_CACHE: str | None = None


def current_language() -> str:
    global _CURRENT_LANGUAGE_CACHE
    if _CURRENT_LANGUAGE_CACHE is not None:
        return _CURRENT_LANGUAGE_CACHE
    settings, _path, _warnings = load_runtime_settings()
    _CURRENT_LANGUAGE_CACHE = str(settings.get("ui", {}).get("language", "zh"))
    return _CURRENT_LANGUAGE_CACHE


def invalidate_language_cache() -> None:
    """丢弃已缓存的语言读取（冻结启动早期可能有人读过早于设置就绪的默认值）。"""
    global _CURRENT_LANGUAGE_CACHE
    _CURRENT_LANGUAGE_CACHE = None


def save_language(language: str) -> None:
    global _CURRENT_LANGUAGE_CACHE
    settings, _path, _warnings = load_runtime_settings()
    settings.setdefault("ui", {})["language"] = language
    save_runtime_settings(settings)
    _CURRENT_LANGUAGE_CACHE = str(language)


def translate(text: str, language: str) -> str:
    if language == "zh":
        return text
    return _TRANSLATIONS.get(language, {}).get(text, text)


def _split_decor(text: str) -> tuple[str, str, str]:
    """Split a label into (leading decoration, body, trailing decoration).

    Handles labels such as "●  游戏 / 内容名称" and "  字幕生成流程  ".
    """
    head = ""
    body = text
    while body.startswith("●"):
        head += "●"
        body = body[1:]
    leading = len(body) - len(body.lstrip())
    head += body[:leading]
    body = body[leading:]
    trailing = len(body) - len(body.rstrip())
    tail = body[len(body) - trailing:] if trailing else ""
    body = body.rstrip()
    return head, body, tail


def _compose(head: str, body: str, tail: str) -> str:
    return head + body + tail


def apply_ui_language(root, language: str | None = None) -> None:
    """Walk the widget tree under `root` and overlay the target language."""
    if language is None:
        language = current_language()
    table = _TRANSLATIONS.get(language, {})
    if language == "zh":
        table = {key: key for key in _KNOWN_KEYS}

    from PySide6.QtWidgets import (
        QAbstractButton,
        QComboBox,
        QGroupBox,
        QLabel,
        QLineEdit,
        QPlainTextEdit,
        QTabWidget,
        QTableWidget,
        QTextEdit,
        QWidget,
    )

    def apply_text(widget, text: str, originals: dict, setter):
        template = widget.property("i18nTemplate")
        if template:
            setter(translate(str(template),language).format(**(widget.property("i18nArguments") or {})))
            return
        dynamic = widget.property("i18nText")
        if dynamic:
            setter(translate(str(dynamic),language))
            return
        if text == "":
            return
        head, body, tail = _split_decor(text)
        key = _widget_token(widget)
        if body in _KNOWN_KEYS or key in originals:
            if key not in originals:
                originals[key] = (head, body, tail)
            _head, _body, _tail = originals[key]
            setter(_compose(_head, table.get(_body, _body), _tail))

    widgets = []
    if isinstance(root, QWidget):
        widgets.append(root)
    widgets.extend(root.findChildren(QWidget))
    for widget in widgets:
        if isinstance(widget, QLabel):
            apply_text(widget, widget.text(), _originals, widget.setText)
        elif isinstance(widget, QAbstractButton):
            apply_text(widget, widget.text(), _originals, widget.setText)
        if isinstance(widget, QGroupBox):
            apply_text(widget, widget.title(), _originals, widget.setTitle)
        if isinstance(widget, QTabWidget):
            key = _widget_token(widget)
            if key not in _original_items:
                tabs = [widget.tabText(index) for index in range(widget.count())]
                if any(tab in _KNOWN_KEYS for tab in tabs):
                    _original_items[key] = tabs
            if key in _original_items:
                for index, tab in enumerate(_original_items[key]):
                    if tab in _KNOWN_KEYS:
                        widget.setTabText(index, table.get(tab, tab))
        for action in widget.actions():
            apply_text(action, action.text(), _originals, action.setText)
            if action.toolTip():
                apply_text(action, action.toolTip(), _original_tips, action.setToolTip)
        if isinstance(widget, (QTextEdit, QPlainTextEdit)):
            apply_text(
                widget, widget.placeholderText(), _original_placeholders,
                widget.setPlaceholderText)
        if isinstance(widget, QLineEdit):
            apply_text(
                widget, widget.placeholderText(), _original_placeholders,
                widget.setPlaceholderText)
        if isinstance(widget, QComboBox):
            placeholder = widget.placeholderText()
            if placeholder:
                apply_text(
                    widget, placeholder, _original_placeholders,
                    widget.setPlaceholderText)
            key = _widget_token(widget)
            count = widget.count()
            if count and key not in _original_items:
                items = [widget.itemText(i) for i in range(count)]
                if any(item in _KNOWN_KEYS for item in items):
                    _original_items[key] = items
            if key in _original_items:
                for index, item in enumerate(_original_items[key]):
                    if item in _KNOWN_KEYS:
                        widget.setItemText(index, table.get(item, item))
        if isinstance(widget, QTableWidget):
            key = _widget_token(widget)
            header = widget.horizontalHeader()
            if widget.columnCount() and key not in _original_table_headers:
                values = []
                for index in range(widget.columnCount()):
                    item = widget.horizontalHeaderItem(index)
                    values.append(item.text() if item is not None else "")
                if any(value in _KNOWN_KEYS for value in values):
                    _original_table_headers[key] = values
            if key in _original_table_headers:
                for index, value in enumerate(_original_table_headers[key]):
                    if value in _KNOWN_KEYS and widget.horizontalHeaderItem(index) is not None:
                        widget.horizontalHeaderItem(index).setText(table.get(value, value))
            for row in range(widget.rowCount()):
                for column in range(widget.columnCount()):
                    item = widget.item(row, column)
                    if item is None:
                        continue
                    cell_key = (key, row, column)
                    value = item.text()
                    if value in _KNOWN_KEYS or cell_key in _original_table_cells:
                        if cell_key not in _original_table_cells:
                            _original_table_cells[cell_key] = value
                        original = _original_table_cells[cell_key]
                        item.setText(table.get(original, original))
        tip = widget.toolTip()
        if tip:
            apply_text(widget, tip, _original_tips, widget.setToolTip)
