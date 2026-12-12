"""Offline status adapter. Run with --check before exporting the video."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REPORT = 'cdbe52dc24fd55ac24040fc706942f8eff013aa1'
LAB = 'evaluation/application-benchmark/results/formal-v1'
LABELS = {'A': 'Codex + web', 'B': 'Same-library text search', 'C': 'Crossroads'}
PINS = {
    'freeze.json': '1fbda88e1c571eed02d5f2c09706e6615a82c6d6d30db5ea3e9d7b2f29048511',
    'run-status.json': '5439295c7d4e6e554952f8359135a77e4e01dcc17e9387f7d45a8fdec402209f',
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(name, digest):
    data = (HERE / 'inputs' / name).read_bytes()
    require(sha256(data).hexdigest() == digest, 'Unexpected source revision: ' + name)
    upstream = ROOT.parent / LAB / name
    if name in PINS and upstream.exists():
        require(upstream.read_bytes() == data, 'Refresh public report and review the cut')
    return json.loads(data)


def extract():
    freeze = load('freeze.json', PINS['freeze.json'])
    ledger = load('run-status.json', PINS['run-status.json'])
    tasks = load('tasks.json', freeze['input_sha256']['tasks'])
    grid = freeze['formal_grid']
    ids = sorted(t['id'] for t in tasks)
    runs = ledger['runs']
    planned = grid['runs']
    repeats = grid['repeats']
    expect = set(product(ids, LABELS, range(1, repeats + 1)))
    actual = {(r['task_id'], r['arm'], r['repeat_id']) for r in runs}
    require(expect == actual and len(actual) == len(runs) == planned == ledger['planned_runs'], 'Grid mismatch')
    require(len(ids) == grid['distinct_tasks'] == ledger['distinct_planned_tasks'], 'Task mismatch')
    require(len(LABELS) == grid['arms'], 'Arm mismatch')
    require(ledger['status'] == 'stopped_by_user' and ledger['formal_quality_comparison_available'] is False,
            'New study status needs a new analysis')
    require(all(r['formal_quality_review'] == r['formal_evidence_review'] == 'not_started' for r in runs),
            'Review status changed')
    arms = []
    for arm, label in LABELS.items():
        counts = Counter(r['status'] for r in runs if r['arm'] == arm)
        require(dict(counts) == ledger['status_counts_by_arm'][arm], 'Arm counts mismatch')
        require(set(counts) <= {'finished', 'stopped_by_user', 'not_started'}, 'Unexpected run state')
        arms.append(dict(id=arm, label=label, planned=grid['planned_per_arm'], sealed=counts['finished'],
                         interrupted=counts['stopped_by_user'], unstarted=counts['not_started']))
    totals = {key: sum(a[key] for a in arms) for key in ('sealed', 'interrupted', 'unstarted')}
    require(sum(totals.values()) == planned and totals['sealed'] == ledger['tool_audit']['sealed_records_audited'],
            'Ledger fails reconciliation')
    sealed = Counter((r['task_id'], r['arm']) for r in runs if r['status'] == 'finished')
    matched = [t for t in ids if all(sealed[t, a] == repeats for a in LABELS)]
    require(matched and matched[0] == 'T05', 'Edit question for new example')
    case = dict(id=matched[0], question='How can we remove spikes without erasing real steps?',
                sealed=[sealed[matched[0], a] for a in LABELS], graded=0,
                selection='Lowest task ID with every scheduled conversation sealed', eligible=matched)
    return dict(status=ledger['status'], planned=planned, **totals, graded=0, arms=arms, case=case,
                tasks=len(ids), repeats=repeats, library=freeze['versions']['library_version'],
                source='Application benchmark · formal-v1 · run-status.json',
                report=f'https://github.com/jojojjjjj/research-crossroads/tree/{REPORT}/{LAB}',
                successfulRelateQueriesFinalSealedC=ledger['tool_audit']['successful_relate_queries_in_final_attempt_of_sealed_C_records'])


def chart(d, detail):
    ink, muted, accent = '#172426', '#46565b', '#14685c'
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">',
             '<rect width="1920" height="1080" fill="#faf9f6"/>',
             '<g font-family="Helvetica Neue,Arial,sans-serif">']

    def label(x, y, size, s, color=ink, weight=400, anchor='start'):
        lines.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{escape(str(s))}</text>')

    def rule(y):
        lines.append(f'<path d="M112 {y}H1808" stroke="#bcc8c7" stroke-width="2"/>')

    case = d['case']
    label(112, 124, 29, 'FORMAL STUDY     /     ' + (case['id'] + '    HEIGHT PROFILE' if detail else 'EXECUTION STATUS'), accent, 600)
    label(1808, 124, 29, 'STOPPED BEFORE REVIEW', muted, 500, 'end')
    title = case['question'] if detail else f"{d['sealed']} of {d['planned']} conversations sealed"
    label(112, 256, 63 if detail else 87, title, ink, 600)
    subtitle = ('One denoising question. Two runs per workflow.' if detail else
                f"{d['tasks']} questions  ×  {len(d['arms'])} workflows  ×  {d['repeats']} runs")
    label(112, 336, 42, subtitle, muted)
    rule(390)
    label(112, 459, 29, 'WORKFLOW', muted, 500)
    if detail:
        for i in range(d['repeats']):
            label(1080 + 440*i, 459, 29, f'RUN {i+1}', muted, 500)
    else:
        label(748, 459, 29, 'SEALED CONVERSATIONS', muted, 500)
        label(1808, 459, 29, 'SEALED / PLANNED', muted, 500, 'end')
    for i, a in enumerate(d['arms']):
        y = 551 + i*109
        label(112, y, 39, a['id'], accent, 600)
        label(197, y, 42, a['label'])
        if detail:
            for j in range(case['sealed'][i]):
                label(1080 + 440*j, y, 40, 'Sealed', accent, 500)
        else:
            for j in range(a['planned']):
                fill = accent if j < a['sealed'] else '#dce2e0'
                lines.append(f'<rect x="{748+32*j}" y="{y-35}" width="26" height="40" fill="{fill}"/>')
            label(1808, y, 43, f"{a['sealed']} / {a['planned']}", ink, 500, 'end')
    rule(830)
    note = ('All six conversations were archived. None was scored.' if detail else
            f"{d['interrupted']} interrupted      ·      {d['unstarted']} never started      ·      {d['graded']} graded")
    label(112, 906, 40, note, ink, 500)
    label(112, 982, 26, d['source'], muted)
    label(1808, 982, 26, 'B and C share library ' + d['library'], muted, 400, 'end')
    return '\n'.join(lines + ['</g></svg>', ''])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Compare without writing')
    args = parser.parse_args()
    data = extract()
    outputs = {ROOT / 'evaluation.json': json.dumps(data, indent=2, ensure_ascii=False) + '\n',
               HERE / 'status.svg': chart(data, False), HERE / 'case.svg': chart(data, True)}
    for path, body in outputs.items():
        if args.check:
            require(path.read_text() == body, 'Out of date: ' + path.name)
        else:
            path.write_text(body)
    print('Verified frozen grid, public status, task hash and outputs.')
