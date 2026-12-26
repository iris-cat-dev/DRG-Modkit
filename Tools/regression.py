"""Run the real CLI, commandlets and packager in a fresh, disposable SDK."""
from datetime import datetime
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from engine import ROOT, WORK, read_json
from handoff import template_files
from mod import json_text, sha256


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def hub_regression(sdk, run):
    run('new', 'mOdHuB', reject=True)
    run('new', 'QAHub', '--modhub', '--title', '  ', reject=True)
    run('new', 'QAHub', '--modhub', '--title', '设置测试', '--author', 'QA', '--version', '2.1.0')
    recipe = sdk / 'Mods/QAHub.json'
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


def regression():
    evidence = WORK / 'Tests' / datetime.now().strftime('%Y%m%d-%H%M%S')
    evidence.mkdir(parents=True)
    results = {'passed': False, 'scope': 'UE 4.27.2 SDK + Cook + PAK, not retail', 'steps': []}
    print('测试证据：', evidence, flush=True)
    with tempfile.TemporaryDirectory(prefix='DRG QA ') as folder:
        sdk = Path(folder)
        for source in template_files():
            rel = source.relative_to(ROOT)
            if rel.parts[0] in ('dist', 'docs', 'Source') or 'Source' in rel.parts or source.suffix == '.md':
                continue
            target = sdk / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        work = sdk / 'Saved/Modkit'

        def run(*args, reject=False):
            print('拒绝校验：' if reject else '运行：', *args, flush=True)
            result = subprocess.run([sys.executable, '-B', '-X', 'utf8', 'Tools/modkit.py', *args],
                                    cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    encoding='utf-8', errors='replace')
            results['steps'].append({'command': list(args), 'expect_rejection': reject,
                                     'exit': result.returncode, 'output': result.stdout})
            require(result.returncode == (1 if reject else 0) and 'Traceback' not in result.stdout,
                    '{}\n{}'.format(args, result.stdout))
            return result.stdout

        try:
            run('doctor')
            run('run', 'SDKBlueprintSmoke', '-nullrhi')
            run('new', '../Outside', reject=True)
            run('new', 'QAEntry', '--message', '洞穴 验收 01')
            run('build', 'QAEntry')
            run('verify', 'QAEntry')
            pak = sdk / 'dist/QAEntry.pak'
            original = sha256(pak)
            recipe = sdk / 'Mods/QAEntry.json'
            run('new', 'QAEntry', reject=True)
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

            # Rebuilding must change scenes without keeping stale entry points or clobbering edits.
            cfg = read_json(recipe)
            cfg.update(entry='InitSpacerig', message='Station 02')
            recipe.write_text(json_text(cfg), encoding='utf-8')
            run('verify', 'QAEntry', reject=True)
            run('generate', 'QAEntry')
            content = sdk / 'Content/QAEntry'
            require(not (content / 'InitCave.uasset').exists(), '切换场景后旧入口仍在')
            source = content / 'WBP_Greeting.uasset'
            clean = source.read_bytes()
            source.write_bytes(clean + b'changed')
            run('build', 'QAEntry', reject=True)
            require(source.read_bytes() == clean + b'changed' and sha256(pak) == original, '误覆盖手改资产或旧发布包')
            source.write_bytes(clean)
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
            hub_regression(sdk, run)
            results['passed'] = True
        except Exception as error:
            results['error'] = str(error)
            raise
        finally:
            (evidence / 'Results.json').write_text(json_text(results), encoding='utf-8')
            for path in work.rglob('*.log'):
                dest = evidence / path.relative_to(work)
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(path, dest)
    print('通过：{} 步。未启动零售游戏。'.format(len(results['steps'])))
