"""Read-only RUNME adapter for the synthetic stack template. Python 3.9+, standard library."""
import argparse
import csv
import json
from pathlib import Path

from dft_agent.checks.acceptance import metrics
from dft_agent.core.resources import ASSETS, digest
from dft_agent.diagnostics.logs import analyze
from dft_agent.project.topology import inspect_stack

DIRECTORY = 'stack_design'
PKG = Path('workspace/package')
BENCHES = ('parallel', 'loopback', 'serial_scan', 'serial_chain')
FLOW_FILE = ASSETS / 'flow.csv'


def default_source():
    """Resolve the optional template input when requested, never on application import."""
    return Path.cwd() / DIRECTORY


def stack_flow() -> list[dict]:
    """Only the stack adapter needs the synthetic stage list."""
    return list(csv.DictReader(FLOW_FILE.read_text(encoding='utf-8').splitlines()))


def __getattr__(name):
    if name == 'FLOW':
        return stack_flow()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def script(pkg, s):
    files = list(pkg.glob('RUNME' + s['id'] + '_*'))
    files = [p for p in files if '.' not in p.name and p.is_file()]
    if len(files) != 1:
        raise ValueError('Expected one script for RUNME' + s['id'])
    return files[0]


def outputs(pkg, s):
    name, task = s['design'], s['task']
    tag = name + '_' + s['view']
    db = pkg / 'tsdb_outdir'
    design = db / 'dft_inserted_designs' / (tag + '.dft_inserted_design')
    if task == 'synthesis':
        yield pkg / (name + '.vg')
    if task in ('insert', 'scan', 'icl', 'writeback'):
        for ext in ('.icl', '.tcd'):
            yield design / (name + ext)
        if task in ('scan', 'writeback'):
            yield design / (name + '.vg')
        if task == 'icl':
            yield design / 'stack.bsdl'
    if task == 'retarget':
        yield from sorted((pkg / (name + '_retargeting.testbenches')).glob('*.v'))
    if task == 'atpg':
        for kind in BENCHES:
            yield pkg / (name + '_atpg.testbenches') / f"{name}_{s['mode']}_{kind}.v"
    if int(s['sims']):
        suffix = s['mode'] + '_' if s['mode'] else ''
        yield db / 'patterns' / (tag + '.patterns_' + suffix + 'signoff') / 'simulation.data_dictionary'


def check(s, log, code, pkg, since=0):
    errors = []
    dc = s['task'] == 'synthesis'
    info = analyze(log, code)
    observed_design = info['design'] if s['task'] == 'atpg' else info['stage_design']
    if not dc and observed_design != s['design']:
        errors.append('wrong or missing current design')
    if s['task'] == 'atpg' and info['mode'] != s['mode']:
        errors.append('wrong or missing current mode')
    if not info['dc_exit' if dc else 'normal_exit']:
        errors.append('missing normal termination')
    errors.extend(e['text'] for e in info['first_errors'])
    if code not in (0, None):
        errors.append('exit ' + str(code))
    counts = info['simulations']
    expected = int(s['sims'])
    if counts != ([[0, 0, 0, expected, 0]] if expected else []):
        errors.append('unexpected simulation summary')
    artifacts = {}
    for p in outputs(pkg, s):
        key = str(p.relative_to(pkg))
        if not p.is_file() or not p.stat().st_size or p.stat().st_mtime_ns < since:
            errors.append('missing, empty or stale: ' + key)
        else:
            artifacts[key] = digest(p)
    if s['task'] == 'retarget':
        groups = {p[:-len(k)-3] for p in artifacts for k in BENCHES if p.endswith('_'+k+'.v')}
        expected_benches = s.get('bench_count')
        if expected_benches is None:
            expected_benches = int(stack_flow()[int(s['id'])]['sims'])
        if (len(artifacts) != expected_benches or
                set(artifacts) != {g+'_'+k+'.v' for g in groups for k in BENCHES}):
            errors.append('incomplete retarget testbench groups')
    if s['task'] in ('retarget', 'atpg'):
        for bench in list(artifacts):
            if bench.endswith('.v'):
                vec = pkg / (bench + '.0.vec')
                if not vec.is_file() or not vec.stat().st_size or vec.stat().st_mtime_ns < since:
                    errors.append('missing, empty or stale vector: ' + vec.name)
                else:
                    artifacts[bench + '.0.vec'] = digest(vec)
    compared = metrics(info, dict(s, coverage=s['task'] == 'atpg' or s.get('coverage')))
    errors.extend(compared['failed'] + compared['missing'])
    status = 'FAIL' if errors else 'INCOMPLETE' if code is None else 'PASS'
    return dict(id=s['id'], status=status, exit=code, errors=errors, simulations=counts,
                tessent=info['tessent'], design=s['design'], mode=s['mode'], task=s['task'],
                ignored_drc=info['ignored_drc'], warning_rules=info['warning_rules'],
                coverage_pct=info['coverage_pct'], artifacts=artifacts,
                warnings=info['warning_count'])


def preflight(case):
    flow = stack_flow()
    pkg = case / PKG
    if not flow or [s['id'] for s in flow] != ['%02d' % n for n in range(1, len(flow)+1)]:
        raise ValueError('expected consecutive stages starting at 01')
    stack = (case / 'design/stack.v').read_text()
    topology = inspect_stack(stack)
    for s in flow:
        src = script(pkg, s)
        body = src.read_text()
        if s['task'] == 'synthesis':
            if s['design'] + '.dc_script' not in body:
                raise ValueError('wrong synthesis script ' + src.name)
        elif 'set_current_design ' + s['design'] not in body:
            raise ValueError('wrong design ' + src.name)
        if s['task'] == 'atpg' and 'set_current_mode ' + s['mode'] not in body:
            raise ValueError('wrong ATPG mode ' + src.name)
    return dict(**topology, simulations=sum(int(s['sims']) for s in flow),
                stages=[dict(s, script=script(pkg, s).name) for s in flow])


def inputs(case):
    files = [p for base in ('design', 'library') for p in (case/base).rglob('*') if p.is_file()]
    files += [script(case/PKG, s) for s in stack_flow()] + list((case/PKG).glob('*.dc_script'))
    return {str(p.relative_to(case)): digest(p) for p in sorted(files)}


def summarize(rows):
    return dict(stages=rows, passed=sum(r['status']=='PASS' for r in rows),
                simulation_passes=sum(c[3] for r in rows for c in r['simulations']),
                complete=len(rows)==len(stack_flow()) and all(r['status']=='PASS' for r in rows))


def audit(root):
    rows = []
    for s in stack_flow():
        name = 'stage' + s['id']
        if (root/(name + '-retry.stdout.log')).exists():
            name += '-retry'
        path = root / (name + '.stdout.log')
        rc = root / (name + '.exit')
        result = check(s, path.read_text(errors='replace'), int(rc.read_text()) if rc.exists() else None,
                       root/'case'/PKG)
        rows.append(dict(result, log=str(path)))
    return summarize(rows)


def verify(run):
    """Recompute stage results without launching any EDA tools."""
    data = json.loads((run/'state.json').read_text())
    case = run/'case'
    if digest(FLOW_FILE) != data['profile'] or inputs(case) != data['inputs']:
        raise ValueError('run inputs changed')
    rows = []
    flow = stack_flow()
    for n, old in enumerate(data['stages'], data['start']):
        s = flow[n-1]
        log = run / ('stage' + s['id'] + '.log')
        rc = log.with_suffix('.exit')
        code = int(rc.read_text()) if rc.exists() else None
        row = check(s, log.read_text(errors='replace'), code, case/PKG)
        if (s['id'] != old['id'] or old['sha256'] != digest(script(case/PKG, s))
                or old.get('log_sha256') != digest(log) or row['artifacts'] != old['artifacts']
                or old['status'] != 'PASS' or code is not None and code != old['exit']):
            row['errors'].append('failed stage or evidence differs from recorded state')
            row['status'] = 'FAIL'
        rows.append(row)
    if not rows:
        raise ValueError('no recorded stages')
    next_stage = data['start'] + len(rows)
    pending = next_stage <= len(flow) and (run/('stage%02d.log'%next_stage)).exists()
    return dict(summarize(rows), start=data['start'], checkpoint=data['checkpoint'],
                unrecorded_log=pending, width_warnings=data['width_warnings'])


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='action', required=True)
    plan = sub.add_parser('plan')
    plan.add_argument('--root', type=Path, help='stack design directory')
    sub.add_parser('verify').add_argument('directory', type=Path)
    a = sub.add_parser('audit')
    a.add_argument('archive', type=Path)
    args = ap.parse_args()
    if args.action == 'plan':
        print(json.dumps(preflight(args.root.resolve() if args.root else default_source()), indent=2))
        return 0
    if args.action == 'audit':
        report = audit(args.archive)
    elif args.action == 'verify':
        report = verify(args.directory)
    print(json.dumps(report, indent=2))
    if any(r['status']=='FAIL' for r in report['stages']):
        return 1
    return 2 if report.get('unrecorded_log') or any(r['status']=='INCOMPLETE' for r in report['stages']) else 0
