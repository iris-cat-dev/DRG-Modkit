"""Migrate the real QAEntry editor files and compare against their cooked baseline."""
import os
import shutil
import subprocess
import wave
from zipfile import ZipFile

from core.engine import read_json
from core.mod import sha256
from tests import require


def regression(sdk, run):
    old = sdk.parent / 'Old Author'
    content = old / 'Content'
    assets = content / 'QAEntry'
    assets.mkdir(parents=True)
    names = ('InitCave', 'WBP_Greeting')
    for name in names:
        shutil.copyfile(sdk / 'Content/QAEntry' / (name + '.uasset'), assets / (name + '.uasset'))
    widget = assets / 'WBP_Greeting.uasset'
    entry = assets / 'InitCave.uasset'
    # A matching short name and an unpublished draft must never extend the whitelist.
    (content / 'Other').mkdir()
    shutil.copyfile(widget, content / 'Other' / widget.name)
    shutil.copyfile(entry, assets / 'Draft.uasset')
    pak = sdk / 'dist/QAEntry.pak'
    digest = sha256(pak)
    raw = old / 'Art'
    (raw / 'a').mkdir(parents=True)
    (raw / 'b').mkdir()
    for folder, z in [('a', 0), ('b', 1)]:
        (raw / folder / 'mesh.obj').write_text('v 0 0 {}\n'.format(z), encoding='ascii')
    shutil.copyfile(raw / 'b/mesh.obj', raw / 'a/duplicate.obj')
    with wave.open(str(raw / '提示.wav'), 'wb') as sound:
        sound.setparams((1, 2, 8000, 0, 'NONE', ''))
        sound.writeframes(bytes(160))
    (raw / '.env').write_text('local only', encoding='ascii')
    original = {file: sha256(file) for file in old.rglob('*') if file.is_file()}

    root = sdk.parent / 'Legacy'
    target = root / 'QAEntry'
    args = ('--content', str(content), '--pak', str(pak), '--root', str(root))
    command = ('legacy-import', 'QAEntry', *args, '--raw', str(raw))
    fix = ('--rename', 'b/mesh.obj=SM_Upper.obj')
    run(*command, '--apply', reject=True)
    run(*command, '--rename', 'b/mesh.obj=../outside.obj', '--apply', reject=True)
    run(*command, '--rename', 'b/mesh.obj=mesh.wav', '--apply', reject=True)
    run(*command, *fix, '--rename', 'a/duplicate.obj=SM_Another.obj', '--apply', reject=True)
    link = raw / 'linked.obj'
    os.link(raw / 'b/mesh.obj', link)
    run(*command, *fix, '--apply', reject=True)
    link.unlink()
    saved = widget.read_bytes()
    widget.unlink()
    run(*command, *fix, '--apply', reject=True)
    cooked = subprocess.check_output([str(sdk / 'Tools/bin/repak/repak.exe'), 'get', str(pak),
                                      'FSD/Content/QAEntry/WBP_Greeting.uasset'])
    entry.write_bytes(cooked)  # different package hash: only the editor header check can reject it
    widget.write_bytes(saved)
    run(*command, *fix, '--apply', reject=True)
    shutil.copyfile(sdk / 'Content/QAEntry/InitCave.uasset', entry)
    run(*command, *fix)
    require(not root.exists(), '预览或拒绝导入时留下了工程目录')

    run(*command, *fix, '--apply')
    project = ('--project', str(target))
    run(*project, 'project-doctor', '--frozen')
    inputs = target / 'Inputs/QAEntry/Legacy'
    report = read_json(inputs / 'Inventory.json')
    recipe = read_json(target / 'Mod.json')
    require(recipe == report['recipe'] and recipe['generator'] == 'manual' and recipe['assets'] == list(names)
            and not recipe['overrides'] and report['baseline']['sha256'] == digest
            and len(report['baseline']['entries']) >= 4, '旧包基线、包根或 manual 清单不正确')
    expected = {'QAEntry/' + name + '.uasset' for name in names}
    files = {p.relative_to(target / 'Content').as_posix(): sha256(p)
             for p in (target / 'Content').rglob('*') if p.is_file()}
    require(files == {p: sha256(content / p) for p in expected}, '复制了未发布文件、Cook 产物或改写了源资产')
    mapping = {item['source']: item for item in report['media']}
    require(mapping['a/duplicate.obj']['duplicateOf'] == 'b/mesh.obj' and report['skipped'] == ['.env']
            and {p.name for p in inputs.rglob('*') if p.is_file()} ==
            {'Inventory.json', 'mesh.obj', 'SM_Upper.obj', '提示.wav'} and
            sha256(inputs / 'Models/SM_Upper.obj') == sha256(raw / 'b/mesh.obj') and
            sha256(inputs / 'Audio/提示.wav') == sha256(raw / '提示.wav'), '素材分组、去重、改名或隐私隔离错误')
    run(*command, *fix, '--apply', reject=True)
    run(*project, 'project-doctor', '--frozen')
    run(*project, 'pack')
    run(*project, 'verify')
    diff = root / 'compare.json'
    run('pak-diff', str(pak), str(target / 'dist/QAEntry.pak'), '--out', str(diff))
    result = read_json(diff)
    require(result['old']['sha256'] == digest and not result['entries']['added'] and not result['entries']['removed'],
            '重打后包条目范围与旧业务基线不符')
    run(*project, 'export')
    with ZipFile(target / 'dist/QAEntry-source.zip') as archive:
        require(not any('/Inputs/' in name or name.endswith('.pak') for name in archive.namelist()),
                '本机素材或基线擅自进入交接包')
    (inputs / 'Models/mesh.obj').write_bytes(b'local edit')
    run(*project, 'project-doctor', '--frozen', reject=True)
    run(*command, *fix, '--apply', reject=True)
    require((inputs / 'Models/mesh.obj').read_bytes() == b'local edit', '重试覆盖了已有工程')

    external = ('legacy-import', 'QAOverrides', *args, '--apply', '--override', '/Game/QAEntry/InitCave')
    run(*external, reject=True)
    run(*external, '--override', '/Game/QAEntry/WBP_Greeting')
    overrides = read_json(root / 'QAOverrides/Mod.json')
    require(not overrides['assets'] and overrides['overrides'] == ['QAEntry/' + name for name in names],
            '纯覆盖业务应保留包路径并逐项批准')
    require(sha256(pak) == digest and {p: sha256(p) for p in old.rglob('*') if p.is_file()} == original,
            '迁移修改了原始业务输入或旧版 PAK')
