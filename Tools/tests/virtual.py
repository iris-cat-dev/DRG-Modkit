"""Reload virtual declarations and keep them out of the manual release."""
from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def virtual_regression(sdk, run, pak, original):
    work = sdk / 'Saved/Modkit'
    run('virtual', 'Examples/Virtual.json')
    run('virtual', 'Examples/Virtual.json', '--verify')
    run('inspect', '/Game/ModkitLab/SM_Demo')
    mesh = read_json(work / 'Inspect/Game/ModkitLab/SM_Demo.json')['mesh']
    lod = mesh['lods'][0]
    require((lod['vertices'], lod['triangles']) == (3, 1), '虚拟网格单三角形未正确重载或解析')

    # The former entrance is gone locally but still present in the previous PAK.
    run('virtual', '/Game/QAEntry/InitCave', '--pak', str(pak))
    run('inspect', '/Game/QAEntry/InitCave')
    bp = read_json(work / 'Inspect/Game/QAEntry/InitCave.json')['blueprint']
    require(bp['parentClass'] == '/Script/Engine.Actor' and
            not any(n.get('function') == 'AddToViewport' for g in bp['graphs'] for n in g['nodes']),
            '从 PAK 推导的蓝图声明必须保留直接父类，不复制行为')

    recipe = sdk / 'Examples/Mods/QAEntry.json'
    cfg = {'generator': 'manual', 'assets': ['InitSpacerig', 'WBP_Greeting'],
           'imports': {'QAEntry/InitSpacerig': ['QAEntry/WBP_Greeting']},
           'overrides': ['ModkitLab/SC_Demo']}
    recipe.write_text(json_text(cfg), encoding='utf-8')
    run('pack', 'QAEntry', reject=True)
    require(sha256(pak) == original, '虚拟资产误发布')
    cfg['declarations'] = cfg.pop('overrides')
    recipe.write_text(json_text(cfg), encoding='utf-8')
    run('pack', 'QAEntry')
    run('verify', 'QAEntry')
    entries = read_json(sdk / 'dist/QAEntry.manifest.json')['files']
    require({p for p in entries if p.endswith('.uasset')} == {
        'FSD/Content/QAEntry/InitSpacerig.uasset', 'FSD/Content/QAEntry/WBP_Greeting.uasset'},
        '旧入口混入或声明资产泄漏')
    with pak.open('ab') as stream:
        stream.write(b'corrupt')
    run('verify', 'QAEntry', reject=True)
