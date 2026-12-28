"""QAHits is built by capture_regression; only its disposable SDK files are used here."""
from contextlib import contextmanager
import os
from types import SimpleNamespace

from commands.acceptance import _lifecycle, _measure, _network, _rounds, _slot
from commands.verification import _checks, check_verification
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
    _manual(sdk, run, work, plan_path, plan)


@contextmanager
def _replace(path, data):
    original = path.read_bytes()
    stamp = path.stat()

    def write(content):
        path.write_bytes(content)
        os.utime(str(path), ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    write(data)
    try:
        yield
    finally:
        write(original)


def _manual(sdk, run, work, plan_path, plan):
    name = 'DRGCheckHits'
    config = {'commandlet': name, 'arguments': ['-Verify']}
    for invalid in (None, {}, dict(config, arbitrary=True), dict(config, commandlet='DRGReport'),
                    dict(config, commandlet='DRGWatchCommandlet'), dict(config, commandlet='X -run=Cook'),
                    dict(config, arguments=[]), dict(config, arguments=['-Verify', '-run=PythonScript']),
                    dict(config, arguments=['-Verify -ExecCmds=Quit'])):
        _reject(check_verification, invalid)
    plan['require'] = ['L1', 'L2']
    plan_path.write_text(json_text(plan), encoding='utf-8')
    recipe = sdk / 'Examples/Mods/QAHits.json'
    data = dict(generator='manual', assets=['InitCave', 'SG_WatchEvents', 'WBP_Watch'], verification=config)
    recipe.write_text(json_text(data), encoding='utf-8')
    collect = ('acceptance-collect', 'QAHits')
    verify = ('acceptance-verify', 'QAHits', '--commandlet')
    run(*collect, reject=True)  # The previous built-in Verify.log is not a manual proof.
    run(*collect, '--sdk', reject=True)
    run(*verify, 'DRGInspect', reject=True)
    require(not (work / 'Verification').exists(), '未授权就启动了清单中的验证器')
    run(*verify, name)
    before = set((work / 'Acceptance').iterdir())
    run(*collect)
    folder, = set((work / 'Acceptance').iterdir()) - before
    run('acceptance-report', 'QAHits', folder.name)
    report = read_json(folder / 'Report.json')
    result = report['levels']['L2']
    proof = sdk / result['source']
    raw = read_json(proof)
    require(result['synthetic'] and result['exit_code'] == 0 and result['commandlet'] == name and
            raw['run'] == result['run'] == proof.parent.name and result['checks'] == raw['checks'] and
            all(item['passed'] is True for item in raw['checks']) and
            not report['business_passed'], 'manual 未核对真实进程、蓝图检查或混淆了 SDK 与实机')
    first = raw['checks'][0]
    for bad in (dict(raw, run='0' * 32), dict(raw, mod='Other'), dict(raw, commandlet='Other'),
                dict(raw, checks=[]), dict(raw, checks=[first, first]), dict(raw, checks=[dict(first, passed=1)]),
                dict(raw, checks=[dict(first, passed=False)])):
        _reject(_checks, bad, 'QAHits', name, result['run'])
    # Preserve timestamps. Even a new collection must reject changed content without relying on old pins.
    editor = sdk / 'Plugins/DRGModkit/Source/DRGModkitEditor/Private/Common'
    for path in (proof, recipe, plan_path, sdk / 'Content/QAHits/InitCave.uasset', editor / 'DRGVerification.cpp'):
        with _replace(path, path.read_bytes() + b' '):
            run(*collect, reject=True)
    receipt, = (sdk.parent / 'DRG-Workspaces').glob('*/Verification/*-QAHits.json')
    with _replace(receipt, json_text(dict(read_json(receipt), exit_code=1)).encode('utf-8')):
        run(*collect, reject=True)
    run(*collect)
    # A real class in the editor module, but not opted in. This failed process must supersede the old run.
    other = dict(data, verification=dict(config, commandlet='DRGInspect'))
    with _replace(recipe, json_text(other).encode('utf-8')):
        run(*verify, 'DRGInspect', reject=True)
    run(*collect, reject=True)
    run('acceptance-report', 'QAHits', folder.name, reject=True)
