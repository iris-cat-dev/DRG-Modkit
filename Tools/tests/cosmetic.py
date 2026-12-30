"""Review real cooked media/entry packages plus a small UE export/import boundary case."""
from commands.cosmetic import compare, history, inspect_document, inventory
from core.engine import read_json
from core.mod import sha256
from core.pak import repak
from tests import require


def physics_history():
    # A nested PhysicsAsset is not a separately shipped top-level PhysicsAsset.
    doc = {'Imports': [
        {'ClassName': 'Package', 'ObjectName': '/Script/Engine', 'OuterIndex': 0},
        {'ClassName': 'Class', 'ObjectName': 'SkeletalMesh', 'OuterIndex': -1},
        {'ClassName': 'Class', 'ObjectName': 'PhysicsAsset', 'OuterIndex': -1}],
        'Exports': [{'ObjectName': 'Shape', 'ClassIndex': -2, 'OuterIndex': 0, 'bIsAsset': True},
                    {'ObjectName': 'Nested', 'ClassIndex': -3, 'OuterIndex': 1, 'bIsAsset': False}]}
    mesh = inspect_document(doc)
    require([e['class'] for e in mesh['exports']] == ['/Script/Engine.SkeletalMesh'], '把子对象计成顶层类型')
    doc['Exports'] = [{'ObjectName': 'Body', 'ClassIndex': -3, 'OuterIndex': 0, 'bIsAsset': True}]
    physics = inspect_document(doc)
    doc['Imports'].extend([{'ClassName': 'Package', 'ObjectName': '/Script/FSD', 'OuterIndex': 0},
                           {'ClassName': 'Class', 'ObjectName': 'HealthComponentBase', 'OuterIndex': -4},
                           {'ClassName': 'Class', 'ObjectName': 'FSDAnimNotify_PlaySound', 'OuterIndex': -4},
                           {'ClassName': 'FSDAnimNotify_PlaySound', 'ObjectName': 'Default__FSDAnimNotify_PlaySound', 'OuterIndex': -4}])
    changed = inspect_document(doc)
    require(changed['gameplayReferences'] == ['/Script/FSD.HealthComponentBase'] and
            changed['nativeReferences'] == ['/Script/FSD.FSDAnimNotify_PlaySound'], '把原生播放通知误算为多个玩法依赖')
    source = {'mount': '../../../'}
    body, extra, entry = '/Game/QA/Body', '/Game/QA/Other', '/Game/QA/InitSpacerig'
    old = {'FSD/Content/QA/Body.uasset': 'a', 'FSD/Content/QA/InitSpacerig.uasset': 'b'}
    new = {'FSD/Content/QA/Body.uasset': 'c', 'FSD/Content/QA/Other.uasset': 'd'}
    before = inventory(source, old, {body: physics, entry: mesh})
    after = inventory(source, new, {body: changed, extra: physics})
    history(after, before)
    changes = compare(old, new, before, after)
    risks = {(r['path'], r['evidence']): r['history'] for r in after['risks']}
    require(risks[body, '/Script/Engine.PhysicsAsset'] == 'existing' and
            risks[extra, '/Script/Engine.PhysicsAsset'] == 'added' and
            risks[body, '/Script/FSD.HealthComponentBase'] == 'added', '已有物理资产、新路径或新增原生玩法引用混淆')
    require(changes['paths'] == {'added': [extra], 'removed': [entry], 'changed': [body]} and
            changes['types'] == {'added': [], 'removed': ['/Script/Engine.SkeletalMesh']} and
            any(r['kind'] == 'entry' and r['path'] == entry for r in before['risks']), '旧入口、类型和改写路径核对错误')
    failed = inventory(source, old, {body: {'unknown': ['无法解码']}, entry: mesh})
    history(after, failed)
    require(all(r['history'] == 'unknown' for r in after['risks'] if r['path'] == body) and
            compare(old, new, failed, after)['types'] is None, '把未解码的旧版当成空基线')


def regression(sdk, run):
    physics_history()
    media, entry = 'dist/QAMedia.pak', 'dist/QAEntry.pak'
    report = sdk / 'Saved/Modkit/QAMedia/Cosmetic.json'
    run('cosmetic-check', 'QAMedia', '--strict')
    result = read_json(report)
    require(result['status'] == 'no-findings' and result['changes'] is None and
            '/Script/Engine.StaticMesh' in result['current']['types'] and
            '/Game/QAMedia/SW_Audio' in result['current']['packages']['/Game/QAMedia/SC_Audio']['dependencies'],
            '纯资产包无入口不应失败；需要真实网格类型和音效依赖')
    run('cosmetic-check', 'QAMedia', '--pak', entry, '--previous', media, '--strict', reject=True)
    result = read_json(report)
    risks = result['current']['risks']
    require(result['current']['source']['sha256'] == sha256(sdk / entry) and
            result['previous']['source']['sha256'] == sha256(sdk / media) and
            any(r['kind'] == 'entry' and r['evidence'] == 'InitCave' and r['history'] == 'added' for r in risks) and
            any(r['kind'] == 'blueprint' and r['path'] == '/Game/QAEntry/WBP_Greeting' for r in risks) and
            '/Script/Engine.StaticMesh' in result['changes']['types']['removed'], '漏查清单外的入口、控件蓝图或类型差异')
    run('cosmetic-check', 'QAMedia', '--previous', media, '--strict')
    require(not any(read_json(report)['changes']['paths'].values()), '相同包产生路径差异')

    stage = sdk / 'CosmeticStage'
    root = stage / 'FSD/Content/QA'
    root.mkdir(parents=True)
    for suffix in ('.uasset', '.uexp'):
        (root / ('Broken' + suffix)).write_bytes(b'not a UE package')
    (stage / 'unexpected.txt').write_bytes(b'outside content')
    broken = sdk / 'BrokenCosmetic.pak'
    repak('pack', '--mount-point', '../../../', '--version', 'V11', stage, broken)
    run('cosmetic-check', 'QAMedia', '--pak', broken.name)
    result = read_json(report)
    require(result['status'] == 'unknown' and {u['path'] for u in result['current']['unknown']} ==
            {'/Game/QA/Broken', 'unexpected.txt'}, '损坏包或额外条目被静默跳过')
    run('cosmetic-check', 'QAMedia', '--pak', broken.name, '--strict', reject=True)
    run('cosmetic-check', 'QAMedia', '--previous', broken.name, '--strict', reject=True)
    require(read_json(report)['changes']['types'] is None, '旧包解码失败仍断言新增类型')
