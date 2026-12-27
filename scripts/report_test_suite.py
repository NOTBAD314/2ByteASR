"""List what failed in one or more scripts/run_test_suite.py result folders.

Prints every failing test with the first line of its error, and every file
that crashed, hung or never ran. In GitHub Actions the same report also goes
to the run's summary page. Exits 1 unless every expected file ran and passed.

With --known, failures on that list do not count: it exits 1 only for others,
and names the entries of the list that no longer fail.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
SUMMARY_LIMIT=900_000  # GitHub drops a step summary above 1 MiB


def outcomes(xml):
    """(tests that ran, failures) of a JUnit file, or None when there are no results to read.

    A failure is (test, first error line), for a failed test or a failed collection.
    """
    try:
        cases=list(ET.parse(xml).getroot().iter('testcase'))
    except (OSError,ET.ParseError):
        return None
    ran=set();found=[]
    for case in cases:
        name=case.get('name') or ''
        if case.find('skipped') is None:ran.add(name)
        node=next((n for n in (case.find('failure'),case.find('error')) if n is not None),None)
        if node is None:continue
        lines=[line[2:].strip() for line in (node.text or '').splitlines() if line.startswith('E ')]
        reason=(lines or (node.get('message') or '').splitlines() or [''])[0]
        found.append((name,reason[:300]))
    return ran,found


def crash_site(log):
    """What Python printed about its crash: the kind, and the stack of the thread it happened in. Else the log's last line."""
    try:
        lines=log.read_text('utf8','replace').splitlines()
    except OSError:
        return []
    # The mark follows the name of the running test on its line. The last one is the crash that ended Python.
    kinds=[(n,found[0]) for n,line in enumerate(lines) if (found:=re.search(r'(Windows fatal exception|Fatal Python error): .*',line))]
    if not kinds:return [line for line in lines if line.strip()][-1:]
    start,kind=kinds[-1]
    stack=[]
    for line in lines[next((n for n in range(start,len(lines)) if lines[n].startswith('Current thread')),len(lines)):]:
        if not line.strip() or re.search(r'[\\/](_pytest|pluggy)[\\/]',line) or len(stack)>20:break
        stack.append(line)
    return [kind,*stack]


def known_failures(path):
    """{file or file::test: kind} from a list like tests/known_failures.txt, whose head explains the kinds."""
    known={}
    for number,line in enumerate(path.read_text('utf8').split('\n'),1):
        line=line.strip()
        if not line or line.startswith('#'):continue
        kind,_,name=line.partition(' ')
        if kind not in (('fails','unstable') if '::' in name else ('crashes','no-results','unstable')) or name in known:
            raise SystemExit(f'{path}, line {number}: not a valid entry, or listed twice: {line}')
        known[name]=kind
    return known


def compare(known,files):
    """(new, gone, unstable) lines for the (file, why it broke, its outcomes) of a run, against the list."""
    new=[];gone=[];unstable=[];listed={}
    for name,kind in known.items():
        if '::' in name and kind=='fails':listed.setdefault(name.split('::',1)[0],[]).append(name.split('::',1)[1])
    for file,why,result in files:
        kind=known.get(file)
        state='no-results' if result is None else 'crashes' if why else ''
        if state and kind=='unstable':unstable.append(f'{file}: {why}')
        elif state and kind not in (state,'no-results'):new.append(f'{file}: {why}')
        elif kind in ('crashes','no-results') and state!=kind:
            gone.append(f'{kind} {file} | '+('has test results now, but still crashes or hangs' if state else 'ends normally now'))
        if result is None:continue
        ran,failed=result
        for name,reason in failed:
            kind=known.get(f'{file}::{name}')
            if not kind:new.append(f'{file}::{name} | {reason}')
            elif kind=='unstable':unstable.append(f'{file}::{name} | {reason}')
        names={name for name,_ in failed}
        gone+=[f'fails {file}::{name} | '+('passes now' if name in ran else 'did not run: skipped, renamed or removed')
               for name in listed.get(file,()) if name not in names]
    seen={file for file,_,_ in files}
    for name,kind in known.items():
        file=name.split('::',1)[0]
        if file not in seen and not (ROOT/file).is_file():gone.append(f'{kind} {name} | the file is gone')
    return new,gone,unstable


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
    parser.add_argument('--known',type=Path,help='list of known failures, which do not count')
    args=parser.parse_args()
    known=known_failures(args.known) if args.known else None
    # A folder is one run's output, or holds several of them side by side.
    results=[path for folder in args.folders
             for path in ([folder/'result.json'] if (folder/'result.json').is_file() else sorted(folder.glob('*/result.json')))]
    counts=dict(passed=0,failed=0,errors=0,skipped=0)
    files=[];broken=[];failed=[];problems=[];sites={};ran=expected=0
    if len(results)!=args.expect:
        problems.append(f'{len(results)} of {args.expect} result folders found: some parts of the suite are missing')
    for path in results:
        result=json.loads(path.read_text('utf8'))
        ran+=len(result['files']);expected+=result['identity_start']['test_files']
        for key in counts:counts[key]+=result['counts'][key]
        problems+=[f"check {check['name']} failed, exit code {check['exit_code']}" for check in result['checks'] if check['exit_code']]
        if 'passed' not in result:problems.append(f'{path.parent.name}: the run stopped before its end')
        for row in result['files']:
            folder=path.parent/row['artifact_dir'].replace('\\','/').rsplit('/',1)[-1]
            tests=outcomes(folder/'junit.xml')
            why=ending(row)
            if tests is None:why=(why or f"exit code {row['exit_code']}")+last_started(folder/'output.log')+'; no test results'
            elif row['exit_code'] and not why and not tests[1]:why=f"exit code {row['exit_code']} without a failing test"
            files.append((row['file'],why,tests))
            if why:broken.append((row['file'],why));sites[f"{row['file']}: {why}"]=crash_site(folder/'output.log')
            if tests:failed+=[(row['file'],name,reason) for name,reason in tests[1]]
    if ran<expected:problems.append(f'only {ran} of {expected} test files ran')
    head=f"{counts['passed']} passed, {counts['failed']} failed, {counts['errors']} errors, {counts['skipped']} skipped in {ran} files"
    new=broken or failed;sections=[]
    if known is not None:
        new,gone,unstable=compare(known,files)
        head+=f'; {len(new)} not on the list of known failures'
        sections=[('New: not on the list of known failures',new),
                  (f'No longer as listed: take these lines out of {args.known.as_posix()}, or correct them',gone),
                  ('Unstable ones on the list that failed this time',unstable)]
        for row in new+unstable:
            if sites.get(row):sections.append((f'Details of {row}',sites[row]))
    good=not (problems or new)
    text=[head,'']
    for title,rows in (('Problems with the run',problems),*sections,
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
