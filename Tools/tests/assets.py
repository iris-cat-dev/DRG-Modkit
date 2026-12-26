"""Inspect the generated UI, cooked calls and engine reference assets."""
from core.engine import read_json
from tests import require


def inspect_assets(sdk, run, pak):
    work = sdk / 'Saved/Modkit'
    run('inspect', '/Game/QAEntry/WBP_Greeting')
    widget = read_json(work / 'Inspect/Game/QAEntry/WBP_Greeting.json')
    require(any(w.get('text') == '洞穴 验收 01' for w in widget['blueprint']['widgets']), '中文消息未保留')
    run('refs', 'QAEntry')
    refs = read_json(work / 'QAEntry/References.json')
    require('/Game/QAEntry/WBP_Greeting' in refs['/Game/QAEntry/InitCave']['dependencies'], '入口丢失 UI 引用')
    run('analyze', '/Game/QAEntry/InitCave', '--pak', str(pak))
    cooked = read_json(work / 'Cooked/QAEntry/Game/QAEntry/InitCave/summary.json')
    calls = {c.split('.')[-1] for f in cooked['functions'] for c in f['calls']}
    require({'AddToViewport', 'RemoveFromParent'} <= calls, 'Cook 后 UI 显示或移除逻辑丢失')

    run('inspect', '/Engine/BasicShapes/BasicShapeMaterial')
    material = read_json(work / 'Inspect/Engine/BasicShapes/BasicShapeMaterial.json')['material']
    nodes = {n['name']: n['class'] for n in material['expressions']}
    require(any(pin['name'] == 'MP_Roughness' and
                nodes.get(pin['source']) == 'MaterialExpressionScalarParameter'
                for pin in material['outputs']), '粗糙度输出未能解析到标量参数')
    fx = 'Tutorial/SubEditors/TutorialAssets/TutorialParticleSystem'
    run('inspect', '/Engine/' + fx)
    emitters = read_json(work / ('Inspect/Engine/' + fx + '.json'))['cascade']['emitters']
    require(any('M_smoke_subUV_blackbody' in (lod['material'] or '') and
                any(m['class'] == 'ParticleModuleLifetime' for m in lod['modules'])
                for emitter in emitters for lod in emitter['lods']), 'Cascade 材质与生命周期模块未关联到同一 LOD')
