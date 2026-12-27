"""Exercise both author formats and switching the shared UE workspace between authors."""
import subprocess
from zipfile import ZipFile

from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def regression(sdk, run):
    (sdk / 'docs/Private.md').write_text('local-only', encoding='utf-8')
    with (sdk / 'docs/README.md').open('a', encoding='utf-8') as stream:
        stream.write('\nInline `<!-- modkit:local -->` example.\r\n<!-- modkit:local -->\ninternal-project-name\n')
    run('project-export', 'QAMedia', '--include', 'Saved/Modkit/Tests/Results.json', reject=True)
    run('project-export', 'QAMedia')
    output = sdk / 'dist/QAMedia-source.zip'
    digest = sha256(output)
    run('project-export', 'QAMedia', reject=True)
    restored = sdk.parent / 'Restored'
    with ZipFile(output) as archive:
        require(all(name.split('/')[1] in {'Mod.json', 'Project.json', 'modkit.cmd', 'Inputs'}
                    for name in archive.namelist()), '轻量交接包含 SDK 或运行文件')
        archive.extractall(restored)
    project = restored / 'QAMedia'
    selected = ('--project', str(project))
    run(*selected, 'project-doctor', '--frozen')
    config = read_json(project / 'Mod.json')
    sound = project / config['audio']
    require(project in sound.parents and sha256(sound) == sha256(sdk / 'short pulse.wav'), '移植后的媒体路径不正确')
    # Rebuild from the portable inputs with neither original available.
    for filename in ('short pulse.wav', 'tetra.obj'):
        (sdk / filename).unlink()
    run(*selected, 'build')
    run(*selected, 'verify')
    manual = project / 'Content/QAMedia/SM_Model.uasset'
    preserved = sha256(manual)
    run('project-new', 'QALight', '--empty')
    light = sdk.parent / 'DRG-Projects/QALight'
    require(not any((light / p).exists() for p in ('Tools', 'Source', 'Plugins', 'Binaries', 'FSD.uproject')),
            '空业务工程重复安装了 SDK')
    run('new', 'QALight', '--message', '隔离项目')
    run('build', 'QALight')
    run('--project', str(light), 'inspect', '/Game/QAMedia/SM_Model', reject=True)
    run(*selected, 'inspect', '/Game/QAMedia/SM_Model')
    require(sha256(manual) == preserved and not (sdk / 'Content/QALight').exists() and
            not (sdk / 'dist/QALight.pak').exists(), '共享工作区串写了业务资产或公共工程')
    marker = light / 'Project.json'
    old = read_json(marker)
    old['sdk'] = '0.0.1'
    marker.write_text(json_text(old), encoding='utf-8')
    run('verify', 'QALight', reject=True)
    run('project-upgrade', 'QALight')
    run('verify', 'QALight')
    _post_cook(sdk, light, run)

    standalone = project / 'dist/full.zip'
    run(*selected, 'export', '--standalone', '--out', str(standalone))
    with ZipFile(standalone) as archive:
        guide = archive.read('QAMedia/docs/README.md')
        require('QAMedia/docs/Private.md' not in archive.namelist() and
                b'Inline `<!-- modkit:local -->` example.' in guide and b'internal-project-name' not in guide and
                not any(name.startswith(('QAMedia/Saved/', 'QAMedia/dist/')) for name in archive.namelist()),
                '业务包包含本机笔记、运行数据或成品')
        archive.extractall(sdk.parent / 'Full')
    full = sdk.parent / 'Full/QAMedia'
    run('--project', str(full), 'project-doctor', '--frozen')
    custom = 'Source/DRGModkitEditor/Private/QASource.cpp'
    source = full / 'Plugins/DRGModkit' / custom
    source.write_text('int QAMediaCounter = 42;', encoding='ascii')
    descriptor = full / 'Plugins/DRGModkit/DRGModkit.uplugin'
    plugin = read_json(descriptor)
    plugin['Plugins'] = [{'Name': 'OnlineSubsystem', 'Enabled': True}]
    descriptor.write_text(json_text(plugin), encoding='utf-8')
    # A custom verifier may need a saved draft that the PAK must not ship.
    (full / 'Mods/QAMedia.json').write_text(json_text({'generator': 'manual', 'assets': ['SM_Model']}), encoding='utf-8')
    assets = full / 'Content/QAMedia'
    assets.mkdir()
    for name in ('SM_Model.uasset', 'SW_Audio.uasset'):
        (assets / name).write_bytes((manual.parent / name).read_bytes())
    migrated = sdk.parent / 'Migrated'
    run('--project', str(full), 'project-migrate', '--root', str(migrated))
    author = migrated / 'QAMedia'
    require(sha256(author / custom) == sha256(source) and not (author / 'Plugins').exists() and
            sha256(author / 'DRGModkit.uplugin') == sha256(descriptor), '迁移遗漏生成器模块依赖或复制了整套插件')
    require(sha256(author / 'Content/QAMedia/SW_Audio.uasset') == sha256(assets / 'SW_Audio.uasset'),
            '本机迁移丢弃了未发布的业务资产')
    run('--project', str(author), 'export')
    with ZipFile(author / 'dist/QAMedia-source.zip') as archive:
        require({p for p in archive.namelist() if p.endswith('.uasset')} == {'QAMedia/Content/QAMedia/SM_Model.uasset'},
                '作者本地草稿进入交接包或丢失发布资产')
    sound.write_bytes(b'damaged')
    run(*selected, 'project-doctor', '--frozen', reject=True)
    require(sha256(output) == digest, '修改或重新导出覆盖了原交接包')


def _post_cook(sdk, light, run):
    recipe = {'generator': 'manual', 'assets': ['InitCave', 'WBP_Greeting']}
    (light / 'Mod.json').write_text(json_text(recipe), encoding='utf-8')
    entry = 'FSD/Content/QALight/WBP_Greeting.uexp'
    script = light / 'Tools/post_cook.py'
    script.parent.mkdir()
    script.write_text("def post_cook(cooked, work):\n"
                      "    path = cooked / " + repr(entry) + "\n"
                      "    path.write_bytes(path.read_bytes().replace('隔离项目'.encode('utf-16-le'),"
                      " '打包文本'.encode('utf-16-le')))\n", encoding='utf-8')
    marker = light / 'Project.json'
    record = read_json(marker)
    record['extra'].append('Tools/post_cook.py')
    record['files']['Tools/post_cook.py'] = sha256(script)
    marker.write_text(json_text(record), encoding='utf-8')
    run('pack', 'QALight', reject=True)  # The project cannot grant itself permission.
    cache = next((sdk.parent / 'DRG-Workspaces').glob('*/Editor')).parent
    pin = cache / 'PostCook/QALight.sha256'
    pin.parent.mkdir()
    pin.write_text(sha256(script), encoding='ascii')
    run('pack', 'QALight')
    run('verify', 'QALight')
    pak = light / 'dist/QALight.pak'
    data = subprocess.check_output([str(sdk / 'Tools/bin/repak/repak.exe'), 'get', str(pak), entry])
    require('打包文本'.encode('utf-16-le') in data and '隔离项目'.encode('utf-16-le') not in data,
            'Cook 后修改未进入已核验的 PAK')
    original = sha256(pak)
    script.write_text("from pathlib import Path\nPath(__file__).with_suffix('.ran').touch()\n", encoding='ascii')
    run('build', 'QALight', reject=True)
    require(not script.with_suffix('.ran').exists() and sha256(pak) == original,
            '脚本变更后仍执行了代码或改写了旧包')
