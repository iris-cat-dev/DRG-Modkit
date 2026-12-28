"""Round trips through the public CLI using only this disposable project's own data."""
from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def patch_regression(sdk, run, source, original):
    target = '/Game/QAEntry/WBP_Greeting'
    option = ('--pak', str(source))
    run('patch-fields', target, *option)
    run('new-patch', 'QAStyle', target, *option, '--set', 'Border_0:Slot=1', reject=True)
    run('new-patch', 'QAStyle', target, *option, '--set', 'Border_0:Padding.Left=31.5',
        '--set', 'Border_0:Padding.Right=0')
    run('build', 'QAStyle', *option)
    run('verify', 'QAStyle')
    patched = sdk / 'dist/QAStyle.pak'
    run('analyze', target, '--pak', str(patched))
    doc = read_json(sdk / 'Saved/Modkit/Cooked/QAStyle/Game/QAEntry/WBP_Greeting/asset.json')
    border = next(e for e in doc['Exports'] if e['ObjectName'] == 'Border_0')
    padding = next(p for p in border['Data'] if p['Name'] == 'Padding')
    values = {p['Name']: p['Value'] for p in padding['Value']}
    require(values['Left'] == 31.5 and values['Right'] in (0, '+0'), '嵌套字段未保留两个独立修改')
    # The source package still resolves by name; rebuilding against changed bytes must fail.
    run('new-patch', 'QADrift', target, *option, '--set', 'Border_0:Padding.Top=9')
    run('build', 'QADrift', '--pak', str(patched), reject=True)
    recipe = sdk / 'Examples/Mods/QAStyle.json'
    cfg = read_json(recipe)
    edits = cfg['patches'][target[6:]]['edits']
    before = sha256(patched)
    for key, value in [('before', 999), ('after', True)]:
        saved = edits[0][key]
        edits[0][key] = value
        recipe.write_text(json_text(cfg), encoding='utf-8')
        run('build', 'QAStyle', *option, reject=True)
        edits[0][key] = saved
    require(sha256(source) == original and sha256(patched) == before, '失败后改写了源包或已验证成品')


def probe_regression(sdk, run):
    target = '/Script/Engine.GameStateBase'
    run('new-watch', 'QAWatch', target, 'GetServerWorldTimeSeconds', '--event', 'OnActorBeginOverlap')
    run('build', 'QAWatch')
    run('verify', 'QAWatch')
    content = sdk / 'Content/QAWatch/InitCave.uasset'
    clean = sha256(content)
    recipe = sdk / 'Examples/Mods/QAWatch.json'
    cfg = read_json(recipe)
    cfg['member'] = 'K2_DestroyActor'
    recipe.write_text(json_text(cfg), encoding='utf-8')
    run('generate', 'QAWatch', reject=True)
    cfg['member'] = 'GetServerWorldTimeSeconds'
    recipe.write_text(json_text(cfg), encoding='utf-8')
    require(sha256(content) == clean, '拒绝非只读函数后未恢复探针')
    run('new-peer', 'QAPeer')
    run('build', 'QAPeer')
    run('verify', 'QAPeer')
    run('peer-test', 'QAPeer')
    folder, = (sdk / 'Saved/Modkit/QAPeer/PeerTests').iterdir()
    host = str(folder / 'DRGPeer_QAPeer_Host.sav')
    client = str(folder / 'DRGPeer_QAPeer_Client.sav')
    run('peer-check', 'QAPeer', host, client)
    run('peer-check', 'QAPeer', host, host, reject=True)
    run('peer-check', 'QAOther', host, client, reject=True)
