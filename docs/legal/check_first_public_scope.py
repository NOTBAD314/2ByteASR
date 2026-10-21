"""Read-only admission check for a future, separate first-public file snapshot.

No copying, deletion, git mutation, credentials, network, or release operations.
GPL-3.0-only is adopted; checking this policy cannot clear third-party gaps.
Unknown binary/source archives need explicit hash review, not filename trust.
"""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def digest(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda: f.read(1024*1024), b''): h.update(b)
    return h.hexdigest()


def check(candidate, policy):
    findings = []
    if policy['status'] != 'approved_for_this_exact_snapshot':
        findings.append({'path': '.', 'reason': '自有 GPL 已采用；第三方组合、源码交付及素材权利仍阻止公开放行'})
    p = candidate / 'LICENSE'
    approved = policy.get('approved_project_license_sha256')
    if not p.is_file() or not approved or digest(p) != approved:
        findings.append({'path': 'LICENSE', 'reason': '根 LICENSE 与已采用 GPL 原文摘要不符；第三方许可不受此规则覆盖'})
    denied = set(policy['denied_directory_names'])
    # Stop at forbidden directory roots; never inspect private user/cache contents.
    stack = [candidate]
    while stack:
        folder = stack.pop()
        for path in sorted(folder.iterdir()):
            relative = path.relative_to(candidate).as_posix()
            if path.is_symlink():
                findings.append({'path':relative, 'reason':'符号链接未审查'}); continue
            if path.name in denied or any((relative+'/').startswith(x) for x in policy['denied_prefixes']):
                findings.append({'path':relative, 'reason':'旧发行/历史/内部材料边界，未获本次公开批准'}); continue
            if any((relative+'/').startswith(x) for x in policy['unreviewed_assets']):
                findings.append({'path':relative, 'reason':'原件再分发权利未确认'}); continue
            if path.is_dir(): stack.append(path); continue
            if path.suffix.lower() in policy['unreviewed_archive_extensions']:
                sha = digest(path)
                if sha in policy['protected_old_setup_sha256'] + policy['other_task_unreviewed_setup_sha256']:
                    findings.append({'path':relative, 'reason':'保留基线或其他任务未审计安装包，不属首次公开许可版本', 'sha256':sha})
                elif sha not in policy['reviewed_archive_sha256']:
                    findings.append({'path':relative, 'reason':'归档/二进制尚未逐件复核，不能随源码自动公开', 'sha256':sha})
    return {'admitted': not findings, 'findings': findings,
        'scope': 'local candidate files only; never approval of remote refs/releases or legal compatibility'}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--candidate', type=Path, required=True)
    args = ap.parse_args(); candidate = args.candidate.resolve()
    if not candidate.is_dir(): ap.error('candidate must be an existing directory')
    policy = json.loads((Path(__file__).with_name('first-public-scope.json')).read_text('utf8'))
    result = check(candidate,policy)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result['admitted'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
