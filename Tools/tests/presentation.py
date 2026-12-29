"""Generated overrides have the same edit/rollback guarantee as private generated assets."""
from commands.lab_pixels import png
from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def regression(sdk, run):
    # media_regression supplies the local tetrahedron and PCM pulse, not any retail art.
    name = 'QAVisual'
    source = sdk / 'Motion.json'
    pose = {'frames': 3, 'fps': 2, 'rig': [
        {'bone': 'Origin', 'parent': -1, 'p': [0, 0, 0], 'q': [0, 0, 0, 1]},
        {'bone': 'Spacer', 'parent': 0},
        {'bone': 'Tip', 'parent': 1, 'p': [0, 0, 1], 'q': [0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 1]}]}
    source.write_text(json_text(pose), encoding='utf-8')
    icon = 'UI/Art/Icons/Icons_Gear/GearIcon_QAVisual_'
    terminal = 'WeaponsNTools/QAVisual/PRW_QAVisual'
    mask = sdk / 'Mask.png'
    mask.write_bytes(png(32, 32, bytes((255 if 6 <= i % 32 < 24 and 4 <= i // 32 < 28 else 0)
                                      for i in range(1024) for _ in range(3))))
    recipe = dict(model='tetra.obj', audio='short pulse.wav', animation=dict(source=source.name,
                  rig='/Game/QAReference/Body', rate=1.25, blendIn=0.1, blendOut=0.3),
                  equipment=dict(target='GrapplingHookGun', first=dict(location=[2, 7, 1]),
                                 third=dict(parent='character', socket='Tip', rotation=[12, 31, 0]),
                                 preview=dict(path=terminal), icons=dict(full=icon+'Full', border=icon+'Border')),
                  material=dict(texture=mask.name, color=[0.1, 0.8, 0.9], pulse=0.3, opacity=0.8, displacement=0.04),
                  sound=dict(pitchByAim=0.25), particles=dict(trigger='action', count=8))
    # The invalid item type is detected after saving the skeleton and preview keys.
    invalid = dict(recipe, equipment=dict(recipe['equipment'], target='PlayerCharacter'))
    config = sdk / 'Presentation.json'
    config.write_text(json_text(invalid), encoding='utf-8')
    run('new-presentation', name, '--config', config.name)
    manifest = sdk / 'Examples/Mods/QAVisual.json'
    run('generate', name, reject=True)
    require(not (sdk / 'Content/QAReference/Body.uasset').exists() and
            not (sdk / 'Content/Character/Vanity2/IconKeys/IKey_WeaponMedium.uasset').exists(),
            '首次生成失败后残留声明，阻止后续修订骨架')
    manifest.write_text(json_text(dict(recipe, generator='presentation')), encoding='utf-8')
    run('build', name)
    run('verify', name)
    release = read_json(sdk / 'dist/QAVisual.manifest.json')
    require(set(release['overrides']) == {terminal, icon+'Full', icon+'Border'} and
            all('/' + p + '.uasset' not in key for p in release['declarations'] for key in release['files']) and
            'QAReference/Body' in release['declarations'], '覆盖缺失或声明混入 PAK')
    files = [sdk / 'Content' / (p+'.uasset') for p in [terminal, icon+'Border', icon+'Full', name+'/A_Motion']]
    old = [sha256(f) for f in files]
    pose['rig'][2]['parent'] = 2
    source.write_text(json_text(pose), encoding='utf-8')
    run('generate', name, reject=True)
    require([sha256(f) for f in files] == old, '动画错误后外部覆盖和已发布骨轨未一起恢复')
    pose['rig'][2]['parent'] = 1
    source.write_text(json_text(pose), encoding='utf-8')
    data = read_json(manifest)
    data['equipment']['icons']['source'] = mask.name
    manifest.write_text(json_text(data), encoding='utf-8')
    run('generate', name)
    original = files[1].read_bytes()
    require(sha256(files[2]) != old[2], '投影图切为自定义遮罩后图标未更新')
    files[1].write_bytes(b'author-owned')
    del data['equipment']['icons']
    manifest.write_text(json_text(data), encoding='utf-8')
    run('generate', name, reject=True)
    require(files[1].read_bytes() == b'author-owned' and files[2].is_file(), '移除图标时覆盖或部分删除了手改内容')
    files[1].write_bytes(original)
    run('generate', name)
    require(not any(f.exists() for f in files[1:3]) and files[0].is_file(), '切换配方后旧图标残留或误删终端')
