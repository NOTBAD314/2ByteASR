"""List what failed in one or more scripts/run_test_suite.py result folders.

Prints every failing test with the first line of its error, and every file
that crashed, hung or never ran. In GitHub Actions the same report also goes
to the run's summary page. Exits 1 unless every expected file ran and passed.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

SUMMARY_LIMIT=900_000  # GitHub drops a step summary above 1 MiB


def failures(xml):
    """(test, first error line) for each failed test or failed collection in a JUnit file."""
    try:
        cases=ET.parse(xml).getroot().iter('testcase')
    except (OSError,ET.ParseError):
        return []
    found=[]
    for case in cases:
        node=next((n for n in (case.find('failure'),case.find('error')) if n is not None),None)
        if node is None:continue
        lines=[line[2:].strip() for line in (node.text or '').splitlines() if line.startswith('E ')]
        reason=(lines or (node.get('message') or '').splitlines() or [''])[0]
        found.append((case.get('name') or '',reason[:300]))
    return found


def ending(row):
    """Why a file has no complete result, or '' when its test outcomes say it all."""
    if row['timed_out']:return 'stopped at the time limit'
    code=row['exit_code']
    if code in (0,1,2):return ''
    return 'crashed or ended early, exit code '+(hex(code) if code>255 else str(code))


def last_started(log):
    """The test a run without results was in, when pytest ran with -vv."""
    try:
        names=re.findall(r'^\S+\.py::(\S+)',log.read_text('utf8','replace'),re.MULTILINE)
    except OSError:
        return ''
    return ' in or after '+names[-1] if names else ''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folders',nargs='+',type=Path)
    parser.add_argument('--expect',type=int,default=1,help='number of result folders there must be')
    args=parser.parse_args()
    # A folder is one run's output, or holds several of them side by side.
    results=[path for folder in args.folders
             for path in ([folder/'result.json'] if (folder/'result.json').is_file() else sorted(folder.glob('*/result.json')))]
    counts=dict(passed=0,failed=0,errors=0,skipped=0)
    broken=[];failed=[];problems=[];ran=expected=0
    if len(results)!=args.expect:
        problems.append(f'{len(results)} of {args.expect} result folders found: some parts of the suite are missing')
    for path in results:
        result=json.loads(path.read_text('utf8'))
        ran+=len(result['files']);expected+=result['identity_start']['test_files']
        for key in counts:counts[key]+=result['counts'][key]
        problems+=[f"check {check['name']} failed, exit code {check['exit_code']}" for check in result['checks'] if check['exit_code']]
        for row in result['files']:
            if not row['exit_code']:continue
            folder=path.parent/row['artifact_dir'].replace('\\','/').rsplit('/',1)[-1]
            tests=failures(folder/'junit.xml')
            failed+=[(row['file'],name,reason) for name,reason in tests]
            if why:=ending(row):
                broken.append((row['file'],why+('' if (folder/'junit.xml').is_file() else last_started(folder/'output.log')+'; no test results')))
            elif not tests:
                broken.append((row['file'],f"exit code {row['exit_code']} without a failing test"))
    if ran<expected:problems.append(f'only {ran} of {expected} test files ran')
    good=not (problems or broken or failed)
    head=f"{counts['passed']} passed, {counts['failed']} failed, {counts['errors']} errors, {counts['skipped']} skipped in {ran} files"
    text=[head,'']
    for title,rows in (('Problems with the run',problems),
                       ('Files that crashed, hung or have no result',[f'{file}: {why}' for file,why in broken]),
                       ('Failing tests',[f'{file}::{name} | {reason}' for file,name,reason in failed])):
        if rows:text+=[f'{title} ({len(rows)})',*('  '+row for row in rows),'']
    report='\n'.join(text)
    print(report,flush=True)
    if summary:=os.environ.get('GITHUB_STEP_SUMMARY'):
        body=report.encode('utf8')[:SUMMARY_LIMIT].decode('utf8','ignore')
        with open(summary,'a',encoding='utf8') as page:
            page.write(f'### {head}\n\n````text\n{body}\n````\n')
    return 0 if good else 1


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf8',errors='replace')
    raise SystemExit(main())
