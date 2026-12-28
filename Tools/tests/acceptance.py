"""QAHits is built by capture_regression; only its disposable SDK files are used here."""
import os
from types import SimpleNamespace

from commands.acceptance import _lifecycle, _measure, _network, _rounds, _slot
from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def _reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise RuntimeError('未拒绝无效业务证据：' + fn.__name__)


def _boundaries(plan):
    # Pure evaluator boundaries, never submitted to Lab or reported as game observations.
    readings = [{'time': 1, 'value': 5}, {'time': 3, 'value': 8}]
    events = [{'time': i, 'seq': i} for i in (1, 2, 3)]
    _reject(_measure, plan, [readings[0], dict(readings[1], value=5)], events)
    _reject(_measure, plan, readings, events[:-1])
    _reject(_measure, plan, readings, events[:2] + events[:1])
    rows = [{'time': i, 'kind': kind, 'round': 'A' if i < 4 else 'B'}
            for i, kind in enumerate(('enter', 'leave', 'return', 'enter'), 1)]
    _lifecycle(_rounds(rows, plan))
    _reject(_lifecycle, _rounds(rows[:2] + rows[3:], plan))
    _reject(_rounds, rows[:3] + [dict(rows[3], round='A')], plan)
    host = {'session': 'one', 'game_version': 'test', 'executable_sha256': 'test', 'pid': 1,
            'exited_at': '1970-01-01T00:00:10+00:00', 'process_created': 1,
            'rounds': [{'round': 'A', 'target': 'object', 'enter': 0, 'events': events}]}
    late = dict(host['rounds'][0], enter=1.5, events=events[1:])
    client = dict(host, pid=2, rounds=[late])
    require(_network(host, client) == [2, 3], '同场迟加入的事件序号错误')
    _reject(_network, host, dict(client, rounds=[dict(late, round='B')]))
    _reject(_network, host, dict(client, rounds=[dict(late, enter=0)]))
    _reject(_network, host, dict(client, rounds=[dict(late, events=[{'time': 3, 'seq': 9}])]))
    _reject(_network, host, host)


def regression(sdk, run):
    args = ('acceptance-plan', 'QAHits', '--scenario', 'Mission', '--metric', 'params.Damage',
            '--event', 'OnTakeAnyDamage', '--direction', 'up', '--min-change', '2', '--triggers', '3')
    run(*args, '--require', 'L1', 'L2', 'L3')
    run(*args, reject=True)
    plan_path = sdk / 'Tests/QAHits/acceptance.json'
    plan = read_json(plan_path)
    work = sdk / 'Saved/Modkit/QAHits'
    run('acceptance-collect', 'QAHits', '--sdk')
    folder, = (work / 'Acceptance').iterdir()
    report = read_json(folder / 'Report.json')
    levels = report['levels']
    require(report['required_passed'] and not report['business_passed'] and levels['L2']['synthetic'] and
            levels['L2']['first'] == 11.25 and levels['L2']['last'] == 13.25 and levels['L2']['triggers'] == 3 and
            levels['L3']['pak_sha256'] == sha256(sdk / 'dist/QAHits.pak') and
            not any(levels[k]['passed'] for k in ('L4', 'L5', 'L6')), '低层验收误报业务成功或未读取实际产物')
    # Preserve a successful SDK report alongside the later deliberate rejections.
    original = folder
    run('acceptance-collect', 'QAHits')
    folder, = (p for p in (work / 'Acceptance').iterdir() if p != original)
    rerun = ('acceptance-report', 'QAHits', folder.name)
    run(*rerun)
    slot = work / 'WatchEvents.sav'
    mod = SimpleNamespace(name='QAHits', generator='watch', data=read_json(sdk / 'Examples/Mods/QAHits.json'))
    _reject(_slot, mod, plan, slot, True)
    _boundaries(plan)
    stamp = slot.stat()
    os.utime(str(slot), ns=(stamp.st_atime_ns, stamp.st_mtime_ns - 1000000000))
    run(*rerun, reject=True)
    require(not read_json(folder / 'Report.json')['levels']['L2']['passed'], '沿用了被替换的 SDK 证据')
    plan['require'] = ['L4', 'L5', 'L6']
    plan_path.write_text(json_text(plan), encoding='utf-8')
    run(*rerun, reject=True)
    run('lab-create', 'QAHits', 'OfflineAcceptance')
    run('acceptance-collect', 'QAHits', '--solo', 'OfflineAcceptance', reject=True)
    rejected, = (p for p in (work / 'Acceptance').iterdir() if p not in (folder, original))
    missing = read_json(rejected / 'Report.json')
    require(not missing['business_passed'] and missing['levels']['L3']['passed'] and
            '未确认部署' in missing['levels']['L4']['reason'] and
            all(not missing['levels'][k]['passed'] for k in plan['require']), '缺少实机取证不应通过')
