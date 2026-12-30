"""Real UE4 morph playback and author-package protection in the disposable SDK."""
from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def regression(sdk, run):
    name = 'QAExpressions'
    assets = sdk / 'Content' / name
    folder = sdk / 'Saved/Modkit' / name
    runs = folder / 'Expressions'
    sample = sdk / 'Examples/Expressions.json'
    recipe = read_json(sample)
    command = ('expressions', name, '--config')
    run('run', 'DRGExpressions', '-Fixture', '-nullrhi')
    folder.mkdir(parents=True, exist_ok=True)
    rig, body, model = (assets / (stem + '.uasset') for stem in ('Rig', 'Body', 'Model'))
    target = assets / 'Expressive.uasset'
    original = {p: sha256(p) for p in (rig, body, model)}

    def variant(**fields):
        path = folder / 'Input.json'
        path.write_text(json_text(dict(recipe, **fields)), encoding='utf-8')
        return str(path)

    def generate(config, *flags):
        previous = set(runs.glob('*/Report.json'))
        run(*command, config, *flags)
        fresh = set(runs.glob('*/Report.json')) - previous
        require(len(fresh) == 1, '重载成功必须留下唯一的新报告')
        report = fresh.pop()
        return read_json(report), report.parent

    first = recipe['expressions'][0]
    for bad in [dict(target=recipe['source']), dict(target='/Game/Other/Clip'), dict(duration=0),
                dict(expressions=[dict(first, fade=True)]), dict(expressions=[dict(first, start=-1)]),
                dict(expressions=[dict(first, fade=.11)]), dict(expressions=[first, dict(first, name='Pinch')]),
                dict(expressions=[dict(first, start=1.95)]), dict(duration=2.1),
                dict(expressions=[dict(first, name='Absent')])]:
        run(*command, variant(**bad), '--update-skeleton', reject=True)
    run(*command, str(sample), reject=True)  # mesh auto-registration must not hide a missing saved mapping
    run(*command, variant(minNeutral=.99), '--update-skeleton', reject=True)
    require(any(runs.glob('*/OriginalSkeleton.uasset')) and any(runs.glob('*/Verify.log')) and
            not any(runs.glob('*/Report.json')) and not target.exists() and
            all(sha256(p) == digest for p, digest in original.items()), '重载失败必须还原骨架、撤销新动画且不产生通过报告')

    result, out = generate(str(sample), '--update-skeleton')
    require(not result['verifyOnly'] and sha256(out / result['backup']) == original[rig] != sha256(rig) and
            sha256(body) == original[body] and sha256(model) == original[model], '仅授权的骨架可更新，须能从备份还原')
    require(result['tracks'] == result['notifies'] == result['otherCurves'] == 1 and
            result['rateScale'] == .75 and result['samples'] >= 120 and abs(result['neutral'] - .6) < .02,
            '身体运动、通知、旁路曲线、播放速率或中性比例不符')
    for pulse in recipe['expressions']:
        values = [r for r in result['playback'] if r['name'] == pulse['name'] and
                  pulse['start'] - .0001 <= r['seconds'] <= pulse['start'] + pulse['duration'] + .0001]
        require(len(values) == 5 and all(abs(row[key] - weight) < .0351
                for row, weight in zip(values, (0, .5, 1, .5, 0)) for key in ('compressed', 'meshWeight')),
                '压缩曲线与实际网格必须同相淡入、到峰、淡出、复原')
    current = {p: sha256(p) for p in (rig, body, model, target)}
    run(*command, str(sample), '--update-skeleton', reject=True)
    run(*command, variant(expressions=[dict(first, start=.7)]), '--verify-only', reject=True)
    verified, _ = generate(str(sample), '--verify-only')
    require(verified['verifyOnly'] and verified['sha256'] == result['sha256'], '只读复验必须重载相同的源和成品')

    # Replace one curve on a copy. Keep the independently active Pinch morph and ignore it in neutral time.
    second = variant(source=recipe['target'], target='/Game/QAExpressions/Alternate', minNeutral=.79,
                     expressions=[dict(first, start=1.8, fade=.1), dict(first, start=0, fade=.1)])
    mixed, _ = generate(second)
    require(mixed['otherCurves'] == 2 and abs(mixed['neutral'] - .8) < .02 and not mixed['backup'] and
            all(sha256(p) == digest for p, digest in current.items()), '首尾三角表情不得改动已有目标、骨架或未配置的 Morph 轨')
