from scripts.performance_lab.compare import compare, exit_code
from tests.test_performance_lab import batch


def test_start_and_order_are_separate_from_average():
    runs=batch()
    for r in runs:
        if r['arm']=='B':
            r['rows'][0]['ms']=180
    c,=compare(runs)
    assert c['status']=='regression' and 'first-action' in c['signals']
    for r in runs:
        for x in r['rows']:
            x['op']='startup'
    assert 'process-start' in compare(runs)[0]['signals']
    for r in runs:
        for x in r['rows']:
            x['ms']=10+(x['i'] if r['arm']=='B' else 0)
            x['op']='split'
    assert 'accumulating' in compare(runs)[0]['signals']


def test_growth_and_non_equivalence():
    runs=[]
    for size,count,delay in [('A',50,0),('C',500,1),('E',10000,200)]:
        group=batch(30,30+delay)
        for r in group:
            r['size']=size
            r['env']['cues']=count
        runs.extend(group)
    assert 'nonlinear' in compare(runs)[-1]['signals']
    runs[-1]['env']['dpr']=1.5
    assert compare(runs)[-1]['status']=='environment'
    runs[-1]['env']['dpr']=1.25
    runs[-1]['load']['cpu']['mean']=98
    assert compare(runs)[-1]['signals']==['load']


def test_devq_missing_or_noisy_never_passes():
    runs=batch()
    for r in runs:
        r['env'].update(lab='off',machine='sample')
    assert compare(runs)[0]['status']=='incomparable'
    for r in runs:
        r.update(quiet=True,outside_cpu=5)
    assert exit_code(compare(runs))==0
    runs[-1]['outside_cpu']=10
    assert exit_code(compare(runs))==2
    runs[-1].update(quiet=False,outside_cpu=0)
    assert compare(runs)[0]['status']=='load'
    runs[-1].update(quiet=True)
    next(r for r in runs if r['arm']=='B')['rows'][0]['ms']=180
    assert 'single-launch' in compare(runs)[0]['signals']
    assert exit_code(compare(runs))==2
