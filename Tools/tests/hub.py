"""Check optional Mod Hub integration, shared declarations and removal."""
from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def hub_regression(sdk, run):
    run('new', 'mOdHuB', reject=True)
    run('new', 'QAHub', '--modhub', '--title', '  ', reject=True)
    run('new', 'QAHub', '--modhub', '--title', '设置测试', '--author', 'QA', '--version', '2.1.0')
    recipe = sdk / 'Examples/Mods/QAHub.json'
    cfg = read_json(recipe)
    run('build', 'QAHub')
    run('verify', 'QAHub')
    report = read_json(sdk / 'dist/QAHub.manifest.json')
    shared = {'_ModHub/IHubMod', '_ModHub/IHubPageWidget'}
    extra = {'SG_Preferences', 'BP_HubBridge', 'WBP_HubSettings'}
    expected = {'FSD/Content/QAHub/' + stem + '.uasset' for stem in extra | {'InitCave', 'WBP_Greeting'}}
    require(set(report['declarations']) == shared and
            all(p.startswith('FSD/Content/QAHub/') for p in report['files']) and
            {p for p in report['files'] if p.endswith('.uasset')} == expected, 'Mod Hub 包缺失或共享声明泄漏')
    run('analyze', '/Game/QAHub/InitCave', '--pak', str(sdk / 'dist/QAHub.pak'))
    entry = read_json(sdk / 'Saved/Modkit/Cooked/QAHub/Game/QAHub/InitCave/summary.json')
    require({p for p in entry['dependencies'] if p.startswith('/Game/')} ==
            {'/Game/QAHub/WBP_Greeting', '/Game/QAHub/SG_Preferences'}, '入口未与 Mod Hub 硬引用隔离')

    declarations = {sdk / 'Content' / (p + '.uasset') for p in shared}
    original = {p: sha256(p) for p in declarations}
    run('new', 'QAHubOther', '--modhub')
    run('generate', 'QAHubOther')
    # A real, otherwise resolvable external package must not be allowed as an override.
    manual = {'generator': 'manual', 'overrides': ['_ModHub/IHubMod']}
    recipe.write_text(json_text(manual), encoding='utf-8')
    run('refs', 'QAHub', reject=True)

    del cfg['hub']
    cfg['entry'] = 'InitSpacerig'
    recipe.write_text(json_text(cfg), encoding='utf-8')
    content = sdk / 'Content/QAHub'
    for stem in sorted(extra):
        source = content / (stem + '.uasset')
        clean = source.read_bytes()
        source.write_bytes(clean + b'changed')
        run('generate', 'QAHub', reject=True)
        require(source.read_bytes() == clean + b'changed', '关闭 Mod Hub 时覆盖手改资产：' + stem)
        source.write_bytes(clean)
    run('build', 'QAHub')
    run('verify', 'QAHub')
    require({p.stem for p in content.glob('*.uasset')} == {'InitSpacerig', 'WBP_Greeting'}, '关闭 Mod Hub 后残留旧包')
    require(all(sha256(p) == digest for p, digest in original.items()), '共享接口被重写或删除')
