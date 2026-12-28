"""Exercise imported content and its consumers without retail or private source data."""
import csv
import math
import struct
import wave

from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def media_regression(sdk, run):
    sound = sdk / 'short pulse.wav'
    with wave.open(str(sound), 'wb') as wav:
        wav.setparams((1, 2, 22050, 0, 'NONE', ''))
        wav.writeframes(b''.join(struct.pack('<h', int(12000 * math.exp(-i / 1100) * math.sin(.45 * i)))
                                 for i in range(5513)))
    model = sdk / 'tetra.obj'
    model.write_text('o Tetra\nv 0 0 0\nv 100 0 0\nv 0 100 0\nv 0 0 100\n'
                     'vt 0 0\nvt 1 0\nvt 0 1\ns off\n'
                     'f 1/1 3/2 2/3\nf 1/1 2/2 4/3\nf 1/1 4/2 3/3\nf 2/1 3/2 4/3\n', encoding='ascii')
    run('new-media', 'QAMedia', '--audio', sound.name, '--model', model.name)
    run('build', 'QAMedia')
    run('verify', 'QAMedia')
    run('inspect', '/Game/QAMedia/SM_Model')
    work = sdk / 'Saved/Modkit'
    mesh = read_json(work / 'Inspect/Game/QAMedia/SM_Model.json')['mesh']
    require(mesh['lods'][0]['triangles'] == 4 and mesh['bounds']['extent'] == [50, 50, 50], '网格三角面或厘米尺度不符')
    run('analyze', '/Game/QAMedia/SW_Audio', '--pak', 'dist/QAMedia.pak')
    wave_asset = read_json(work / 'Cooked/QAMedia/Game/QAMedia/SW_Audio/asset.json')['Exports'][0]
    info = {p['Name']: p['Value'] for p in wave_asset['Data']}
    require((info['SampleRate'], info['NumChannels'], info['TotalSamples']) == (22050, 1, 5513), '音频采样与源文件不符')
    original = sound.read_bytes()
    delivered = sha256(sdk / 'dist/QAMedia.pak')
    sound.write_bytes(original[:-2] + bytes([original[-2] ^ 1, original[-1]]))
    run('pack', 'QAMedia', reject=True)
    sound.write_bytes(original)
    require(sha256(sdk / 'dist/QAMedia.pak') == delivered, '源 WAV 变化后覆盖了旧成品')


def data_regression(sdk, run):
    run('run', 'PythonScript', '-nullrhi',
        "-script=import runpy,unreal;runpy.run_path(unreal.Paths.project_dir()+'Tools/tests/ue_data.py')")
    recipe = {'generator': 'manual', 'assets': ['DT_Prices', 'Resistance', 'Original'],
              'declarations': ['QAMedia/SW_Audio']}
    (sdk / 'Examples/Mods/QAData.json').write_text(json_text(recipe), encoding='utf-8')
    run('pack', 'QAData')
    source = ('--pak', 'dist/QAData.pak')
    table = '/Game/QAData/DT_Prices'
    run('table-export', table, *source, '--out', 'prices.csv')
    with (sdk / 'prices.csv').open(encoding='utf-8-sig', newline='') as stream:
        cells = list(csv.DictReader(stream))
    for cell in cells:
        if cell['column'] == 'CreditCost.Min':
            cell['after'] = '0' if cell['row'] == 'Alpha' else '31'
    with (sdk / 'edit.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, list(cells[0]))
        writer.writeheader()
        writer.writerows(reversed(cells))
    run('new-table', 'QATier', 'edit.csv', *source)
    run('build', 'QATier', *source)
    run('new-table', 'QAStale', 'edit.csv', '--pak', 'dist/QATier.pak', reject=True)
    run('analyze', table, '--pak', 'dist/QATier.pak')
    cooked = sdk / 'Saved/Modkit/Cooked'
    rows = read_json(cooked / 'QATier/Game/QAData/DT_Prices/asset.json')['Exports'][0]['Table']['Data']
    costs = {row['Name']: {p['Name']: p['Value'] for p in next(
        item['Value'] for item in row['Value'] if item['Name'] == 'CreditCost')} for row in rows}
    require(costs == {'Alpha': {'Min': 0, 'Max': 60}, 'Beta': {'Min': 31, 'Max': 80}}, 'CSV 未按行名、嵌套列精确更新')

    package = '/Game/QAData/Resistance'
    inputs = (*source, '--target-pak', 'dist/QAMedia.pak')
    run('new-patch', 'QACue', package, *inputs, '--replace', 'Resistance:FireSound=/Game/QAMedia/SM_Model.SM_Model', reject=True)
    run('new-patch', 'QACue', package, *inputs, '--replace', 'Resistance:FireSound=/Game/QAMedia/SC_Audio.SC_Audio')
    run('build', 'QACue', *inputs)
    run('analyze', package, '--pak', 'dist/QACue.pak')
    doc = read_json(cooked / 'QACue/Game/QAData/Resistance/asset.json')
    owner = doc['Exports'][0]
    refs = {p['Name']: p['Value'] for p in owner['Data']}
    imports = doc['Imports']

    def resolve(index):
        item = imports[-index - 1]
        return imports[-item['OuterIndex'] - 1]['ObjectName'] + '.' + item['ObjectName']

    require(resolve(refs['FireSound']) == '/Game/QAMedia/SC_Audio.SC_Audio' and
            resolve(refs['IceSound']) == '/Game/QAData/Original.Original' and
            {refs['FireSound'], refs['IceSound']} <= set(owner['CreateBeforeSerializationDependencies']),
            '共享音效串改或丢失预加载依赖')


def capture_regression(sdk, run):
    run('new-watch', 'QAHits', '/Script/Engine.Pawn', 'CustomTimeDilation', '--capture', reject=True)
    run('new-watch', 'QAHits', '/Script/Engine.Pawn', 'CustomTimeDilation', '--event', 'OnTakeAnyDamage', '--capture')
    run('build', 'QAHits')
    slot = 'Saved/Modkit/QAHits/WatchEvents.sav'
    run('event-read', 'QAHits', slot, '--out', 'hits.json')
    rows = read_json(sdk / 'hits.json')
    require([(r['seq'], r['time'], r['value'], r['params']['Damage']) for r in rows] ==
            [(1, 1, 3.625, 11.25), (2, 2, 4.875, 12.25), (3, 3, 6.375, 13.25)] and
            all(r['target'] == r['params']['DamagedActor'] for r in rows) and len({r['target'] for r in rows}) == 3,
            '事件丢失、跨目标串样或读到了上次 HUD 刷新的旧值')
    run('event-read', 'Other', slot, reject=True)
    (sdk / 'broken.sav').write_bytes((sdk / slot).read_bytes()[:-9])
    run('event-read', 'QAHits', 'broken.sav', reject=True)
