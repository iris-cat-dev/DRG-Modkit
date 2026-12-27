"""Exercise the generated listener in two isolated UE lifetimes, then compare the real GVAS files."""
from core.engine import read_json
from tests import require


def regression(sdk, run):
    state = ('--source', 'State', '/Script/Engine.GameStateBase', 'CustomTimeDilation', 'OnActorBeginOverlap')
    run('new-trace', 'QATrace', *state, reject=True)
    run('new-trace', 'QATrace', *state, '--source', 'Again', *state[2:], reject=True)
    run('new-trace', 'QATrace', *state, '--watch', 'DamageTrace', '--watch', 'HealthWatch')
    run('build', 'QATrace')
    run('verify', 'QATrace')
    slot = 'Saved/Modkit/QATrace/Trace.sav'
    raw = (sdk / slot).read_bytes()
    (sdk / 'first.sav').write_bytes(raw)
    run('trace-read', 'QATrace', slot, '--out', 'timeline.json')
    trace = read_json(sdk / 'timeline.json')
    rows = trace['events']
    require(trace['origin'] == 'SDK' and trace['total'] == 4 and
            [(r['seq'], r['time'], r['source']) for r in rows] == [
                (1, .25, 'State'), (2, .5, 'DamageTrace'), (3, .75, 'State'), (4, 1, 'DamageTrace')] and
            [(r['value'], r['params']['Damage']) for r in rows[1::2]] == [(1.125, 12.25), (2.125, 14.25)] and
            rows[1]['target'] != rows[3]['target'], '多路采集丢失顺序、时间、即时值或换目标后的事件')
    pairing = ('--pair', 'State', 'DamageTrace', '--pair', 'DamageTrace', 'HealthWatch')
    run('trace-report', 'QATrace', slot, '--session', trace['session'], '--expect', 'DamageTrace', '3',
        '--expect', 'State', '1', '--duplicate-window', '.5', *pairing, '--out', 'trace-report.json')
    report = read_json(sdk / 'trace-report.json')
    require(report['sources']['DamageTrace']['missing'] == 1 and report['sources']['State']['excess'] == 1 and
            report['sources']['State']['possible_duplicates'] == [3] and report['silent_sources'] == ['HealthWatch'] and
            report['sources']['DamageTrace']['intervals_seconds'] == [.5] and
            report['pairs'][0]['latency_seconds']['mean'] == .25 and report['pairs'][1]['missing_end'] == [2, 4],
            '事件重复、缺失或跨源间隔判断错误')
    run('trace-read', 'Other', slot, reject=True)
    run('event-read', 'QATrace', slot, reject=True)
    run('trace-read', 'QATrace', slot, '--session', '0' * 32, reject=True)
    run('trace-report', 'QATrace', slot, '--duplicate-window', 'nan', reject=True)
    run('trace-report', 'QATrace', slot, '--pair', 'State', 'Unknown', reject=True)
    run('trace-compare', 'QATrace', 'first.sav', slot, reject=True)
    (sdk / 'short-trace.sav').write_bytes(raw[:-9])
    run('trace-read', 'QATrace', 'short-trace.sav', reject=True)
    run('acceptance-plan', 'QATrace', '--scenario', 'Mission', '--event', 'OnTakeAnyDamage',
        '--metric', 'params.Damage', '--direction', 'up', '--min-change', '2', '--triggers', '2',
        '--require', 'L1', 'L2', 'L3')
    run('acceptance-collect', 'QATrace', '--sdk')
    report_path, = (sdk / 'Saved/Modkit/QATrace/Acceptance').glob('*/Report.json')
    evidence = read_json(report_path)
    sample = evidence['levels']['L2']
    require(sample['round'] != trace['session'] and sample['alias'] == 'DamageTrace' and
            sample['delta'] == 2 and sample['triggers'] == 2 and not evidence['business_passed'],
            '验收混淆了采集场次、事件源或 SDK 和实机证据')
    run('trace-compare', 'QATrace', 'first.sav', slot, *pairing, '--out', 'trace-diff.json')
    diff = read_json(sdk / 'trace-diff.json')
    require(diff['first']['session'] != diff['second']['session'] and
            diff['second_minus_first']['sources']['DamageTrace']['total'] == 0 and
            diff['second_minus_first']['pairs'][0]['mean_latency_seconds'] == 0,
            '跨次场次识别或间隔比较错误')
