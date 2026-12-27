"""Shared, explicit SDK boundary for a clean template and independent author projects."""
import hashlib
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

from core.context import plain
from core.engine import DIST, REPAK, ROOT, SDK, TOOLS, UAS, WORK, read_json
from core.mod import Mod, sha256
from packaging.pack import verify

PUBLIC = TOOLS / 'packaging/Template.json'
EDITOR = SDK / 'Plugins/DRGModkit'
SEAL = TOOLS / 'packaging/Editor.sha256'
LOCAL = re.compile(rb'(?m)^[ \t]*<!-- modkit:local -->[ \t]*\r?$')
SOURCE = ('.cs', '.cpp', '.h', '.inl')


def public_bytes(path):
    data = path.read_bytes()
    if path.suffix.lower() == '.md':
        marker = LOCAL.search(data)
        if marker:
            data = data[:marker.start()].rstrip() + b'\n'
    return data


def safe_file(path, root=ROOT):
    # Python 3.7 on Windows does not resolve every junction with Path.resolve().
    relative = path.relative_to(root)
    if '..' in relative.parts or not path.is_file():
        raise ValueError('交接输入缺失或路径越界：' + str(path))
    item = root
    for part in relative.parts:
        item = item / part
        if item.is_symlink() or getattr(item.lstat(), 'st_file_attributes', 0) & 0x400:
            raise ValueError('交接不跟随文件链接或目录联接：' + str(item))
    return path


def editor_fingerprint():
    # Seal all SDK reflection sources as well as the commandlets: extra C++ must not leak
    # into a clean template through another module's Source tree or prebuilt DLL.
    spec = read_json(PUBLIC)
    listed = set(spec['editor'])
    actual = {p.relative_to(EDITOR).as_posix() for p in source_files(EDITOR / 'Source')}
    if listed != actual:
        raise ValueError('编辑器源码与公共清单不符，请隔离业务代码或复核 Template.json：' + str(sorted(listed ^ actual)))
    digest = hashlib.sha256()
    for path in sorted(module_files(spec)):
        name = path.relative_to(SDK).as_posix()
        safe_file(path, SDK)
        if path.suffix == '.dll':
            content = bytes.fromhex(sha256(path))
        else:
            content = hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).digest()
        digest.update(name.encode('utf-8') + b'\0' + content)
    return digest.hexdigest()


def seal_editor():
    if (ROOT / 'Project.json').exists():
        raise ValueError('业务工程不能登记为公共模板。')
    SEAL.write_text(editor_fingerprint() + '\n', encoding='ascii')
    print('已登记公共编辑器源码及 DLL：', SEAL)


def require_template():
    if (SDK / 'Project.json').exists():
        raise ValueError('请从公共工具包创建工程或交接模板；业务源码交接用 project-export。')
    if not SEAL.is_file() or SEAL.read_text(encoding='ascii').strip() != editor_fingerprint():
        raise ValueError('预编译编辑器与公共指纹不符；维护者确认无业务代码后用 compile --template 重建登记。')


def template_files():
    for name in ('README.md', 'AGENTS.md', 'CLAUDE.md', 'LICENSE', '.gitignore',
                 'modkit.cmd', 'Start.cmd', 'Content/.gitkeep',
                 'Mods/HelloMiner.json', 'dist/HelloMiner.pak', 'dist/HelloMiner.manifest.json',
                 'Mods/HubMiner.json', 'dist/HubMiner.pak', 'dist/HubMiner.manifest.json',
                 'Mods/HealthWatch.json', 'Mods/PeerProbe.json', 'Mods/DamageTrace.json',
                 'Examples/Virtual.json'):
        yield SDK / name
    yield REPAK
    yield REPAK.with_name('LICENSE-MIT')
    yield UAS
    yield PUBLIC
    yield SEAL
    spec = read_json(PUBLIC)
    for name in spec['public']:
        yield SDK / name
    yield from ue_files()


def source_files(folder):
    if plain(folder).is_dir():
        for path in folder.iterdir():
            if plain(path).is_dir():
                yield from source_files(path)
            elif path.suffix in SOURCE:
                yield path


def ue_files(source=True, binaries=True):
    yield SDK / 'BlueprintNativeCalls.csv'
    for name in ('Editor', 'Engine', 'Game', 'GameUserSettings', 'GameplayTags', 'Input'):
        yield SDK / ('Config/Default' + name + '.ini')
    yield from module_files(read_json(PUBLIC), source, binaries)


def module_files(spec, source=True, binaries=True):
    yield SDK / 'FSD.uproject'
    if source:
        for name in spec['editor']:
            yield EDITOR / name
    plugins = [SDK / name for name in spec['plugins']]
    yield from plugins
    for folder in [SDK] + [p.parent for p in plugins]:
        if source and folder != EDITOR:
            yield from source_files(folder / 'Source')
        if not binaries:
            continue
        manifest = folder / 'Binaries/Win64/UE4Editor.modules'
        yield manifest
        for dll in read_json(manifest)['Modules'].values():
            if Path(dll).name != dll or not dll.startswith('UE4Editor-') or not dll.endswith('.dll'):
                raise ValueError('编辑器模块名称无效：' + dll)
            yield manifest.parent / dll


def handoff():
    require_template()
    for name, with_hub in (('HelloMiner', False), ('HubMiner', True)):
        sample = Mod(name)
        if not sample.starter or sample.hub != with_hub:
            raise ValueError('交接包需要普通 HelloMiner 和带 Mod Hub 的两个 starter。')
        verify(sample)
    temp = WORK / 'DRG-Modkit.zip'
    dest = DIST / temp.name
    with ZipFile(temp, 'w', compression=ZIP_DEFLATED) as archive:
        for path in sorted(template_files()):
            safe_file(path)
            name = 'DRG-Modkit/' + path.relative_to(ROOT).as_posix()
            if path.suffix == '.md':
                archive.writestr(name, public_bytes(path))
            else:
                archive.write(path, name)
    temp.replace(dest)
    print('模板：{}\nSHA-256 {}'.format(dest, sha256(dest)))
