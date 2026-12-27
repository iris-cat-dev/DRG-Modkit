"""Use the generated QAWatch (after probe_regression), not a shadow implementation."""
from commands.lifecycle import editor_flow
from core.engine import read_json
from tests import require


def regression(sdk, run):
    work = sdk / 'Saved/Modkit'
    run('run', 'DRGLifecycle', '-nullrhi')
    require('DRG_LIFECYCLE_OK' in (work / 'DRGLifecycle.log').read_text(encoding='utf-8-sig'),
            '缺少等待中断、已使用后退场和重入结果')

    for options in [(), ('--pak', 'dist/QAWatch.pak')]:
        run('lifecycle-check', 'QAWatch', *options, '--strict')
        report = read_json(work / 'QAWatch/Lifecycle.json')
        actor = next(p for p in report['packages'] if p['package'] == '/Game/QAWatch/InitCave')
        require(report['status'] == 'no-findings' and 'ReceiveEndPlay' in actor['exits']['EndPlay'],
                '未定位实际入口或 EndPlay')
        for kind in ('timer', 'delegate', 'widget'):
            ops = [o for o in actor['operations'] if o['kind'] == kind]
            require(any(o['action'] == 'start' for o in ops) and
                    any(o['action'] == 'stop' and 'EndPlay' in o['fromExit'] for o in ops),
                    '未沿 EndPlay 执行线确认清理：' + kind)

    # Change only the originating event in memory, keeping real QAWatch wires.
    # This checks the classifier, not another execution of the Blueprint.
    doc = read_json(work / 'Inspect/Game/QAWatch/InitCave.json')
    end = next(n for g in doc['blueprint']['graphs'] for n in g['nodes'] if n.get('function') == 'ReceiveEndPlay')
    for event, category in [('ReceiveDestroyed', 'Destroyed'), ('OnMatchEnded', 'settlement')]:
        end['function'] = event
        result = editor_flow(doc).report()
        require(category in result['exits'] and any('timer' in r and category in r for r in result['risks']),
                '仅销毁或仅结算不能覆盖直接切图：' + event)

    run('new', 'QALateExit', '--message', 'Remove after delay')
    run('build', 'QALateExit')
    for options in [(), ('--pak', 'dist/QALateExit.pak')]:
        run('lifecycle-check', 'QALateExit', *options, '--strict', reject=True)
        report = read_json(work / 'QALateExit/Lifecycle.json')
        risks = [r for p in report['packages'] for r in p['risks']]
        require(report['status'] == 'risk' and any('Delay' in r for r in risks) and
                any('AddToViewport' in r for r in risks), '错误地将延迟后移除控件当作退场清理')
    run('lifecycle-check', 'QAWatch', '--pak', 'dist/QALateExit.pak', '--strict', reject=True)
    require(read_json(work / 'QAWatch/Lifecycle.json')['status'] == 'unknown', '缺包未单独报告')
