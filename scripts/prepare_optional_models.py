# SPDX-License-Identifier: GPL-3.0-only
"""Retired bootstrap: the removed models cannot be downloaded or installed."""
import sys


def main():
    print('DiariZen v2 / VibeVoice-ASR-Streaming 已移除；此准备入口已停用，不会下载模型或安装运行库。', file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
