"""Upload the local models/ directory to ModelScope for fast in-China pulls.

One-time setup for the maintainer:
1. Register at https://modelscope.cn and create an access token.
2. Set MODELSCOPE_API_TOKEN (and optionally 2BYTEASR_MODELSCOPE_ORG).
3. Run: .venv-main\\Scripts\\python.exe scripts\\sync_models_to_modelscope.py
   (installs the modelscope SDK on first run).

Users then get ModelScope as the preferred direct-link source by setting
2BYTEASR_MODELSCOPE_ORG=<your org> before download_models.bat.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models"

# 本地模型目录名 -> ModelScope 仓库名（短名，下载端按此拼直链）
REPOS = {
    "MOSS-Transcribe-Diarize": "MOSS-Transcribe-Diarize",
    "FireRedVAD": "FireRedVAD",
    "FireRedASR2-AED": "FireRedASR2-AED",
    "Qwen3-ASR-1.7B": "Qwen3-ASR-1.7B",
    "spkrec-ecapa-voxceleb": "spkrec-ecapa-voxceleb",
}


def main() -> int:
    token = os.environ.get("MODELSCOPE_API_TOKEN", "").strip()
    if not token:
        print("请先设置 MODELSCOPE_API_TOKEN（在 https://modelscope.cn 创建访问令牌）")
        return 1
    org = os.environ.get("2BYTEASR_MODELSCOPE_ORG", "").strip()
    if not org:
        org = input("ModelScope 组织名（个人空间名，下载端也用它）：").strip()
    if not org:
        print("缺少组织名")
        return 1

    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--quiet", "modelscope"],
        check=False,
    )
    try:
        from modelscope import HubApi
    except ImportError as exc:
        print(f"modelscope SDK 安装失败：{exc}")
        return 1

    api = HubApi()
    api.login(token)

    missing = [name for name in REPOS if not (MODELS / name).is_dir()]
    if missing:
        print(f"本地缺少模型目录：{missing}（先运行 download_models.bat 下载模型）")
        return 1

    for local_name, repo_name in REPOS.items():
        target = f"{org}/{repo_name}"
        print(f"[上传] {local_name} -> {target}")
        try:
            api.push_model(model_id=target, local_dir=str(MODELS / local_name))
            print(f"[完成] {target}")
        except Exception as exc:  # noqa: BLE001
            print(f"[失败] {target}：{exc}")
            return 1
    print(f"全部上传完成。用户设置 2BYTEASR_MODELSCOPE_ORG={org} 后即可优先从魔搭下载。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
