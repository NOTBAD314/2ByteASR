# Contributing

## 文档贡献 / Documentation changes

请先读[文档写作与维护约定](docs/WRITING_GUIDE.md)：先用普通人的说法说明前后变化、验证范围和未完成事项，再保留开发细节。修改文档后刷新目录并检查链接。 / Start with the user-visible change, verification scope, and remaining limitations, then provide technical details. Refresh and check the document index after edits.

2ByteASR currently targets Windows 10/11 with an NVIDIA CUDA GPU. Changes that affect subtitle text, speaker assignment, timing, caching, or output paths should include a regression test.

## Contribution license

New original contributions must be submitted by someone entitled to contribute them and are provided under the project's **GPL-3.0-only** license. See [LICENSE](LICENSE) and [PROJECT_LICENSE.md](PROJECT_LICENSE.md). Clearly identify any third-party content, its exact source, license and required notices; do not submit incompatible code, credentials, private data or assets you cannot redistribute.

Contributors retain their copyrights and attribution. This is not a copyright assignment or a grant allowing the author to unconditionally relicense everyone's contributions as proprietary software. Preserve legitimate third-party copyright, LICENSE and NOTICE files. Earlier contributions under different terms require their own rights analysis; this rule does not retroactively change them.

## Development setup

1. Run `setup_environment.bat`.
2. Run `download_models.bat` only when a GPU integration test is required.
3. Run `run_tests.bat` before submitting a change.

The unit test suite is intentionally offline and does not require model weights or a GPU. Do not commit media, model weights, task reports, voiceprints, API responses, or credentials.

Many unit tests fail for known reasons. CI compares each run with `tests/known_failures.txt` and is red only for failures that are not on it. It runs a file with such a failure a second time: what fails only once does not turn CI red, but is reported as a warning. When it reports entries that no longer fail, remove those lines.

The release hygiene check works the same way in CI, with `tests/known_hygiene_findings.txt`. Before a release it runs without that list, and every finding counts.

## Change guidelines

- Keep `twobyteasr_settings.json` free of secrets.
- Preserve transactional subtitle output: a failed task must not replace a valid existing result with a partial file.
- Add or update fixtures for segmentation and timing behavior changes.
- Keep public dependencies and model/source revisions synchronized with `dependencies.lock.json` and `THIRD_PARTY_NOTICES.md`.
- Format user-visible errors in clear Chinese and include the exact recovery command when possible.
