"""Cook into a disposable sandbox. Only stage files derived from the manifest."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import tempfile

from analysis.assets import studio
from analysis.hub import check_implementation
from core.context import RECORD, ROOT
from core.engine import CACHE, DIST, SDK, UE_ROOT, commandlet, read_json
from core.mod import json_text, sha256
from core.pak import MOUNT, OPTIONAL, REQUIRED, repak

FORBIDDEN = ('/Script/DRGModkitEditor', '/Script/FSDSDKEditor', '/Script/Terracotta', '/Script/UnrealEd')


def cook(mod, base):
    # UE 4.27: adding -SkipSoftReferences explicitly also disables CookDir enumeration.
    # Never remove the project's NeverCook rules on disk. Lift specific roots for this cook only.
    roots = {p.split('/')[0] for p in mod.overrides + mod.declarations}
    config = base / 'DefaultGame.ini'
    settings = (SDK / 'Config/DefaultGame.ini').read_bytes()
    for folder in roots:
        settings = settings.replace(('+DirectoriesToNeverCook=(Path="/Game/' + folder + '")').encode(), b'')
    config.write_bytes(settings)
    content = UE_ROOT / 'Content'
    folders = {(content / p).parent.as_posix() for p in mod.overrides}
    if mod.owned:
        folders.add((content / mod.name).as_posix())
    commandlet('Cook', mod.work / 'Cook.log', '-TargetPlatform=WindowsNoEditor',
               '-DefGameIni=' + config.as_posix(), '-OutputDir=' + base.as_posix() + '/[Platform]',
               '-NoDefaultMaps', '-NoGameAlwaysCook', '-SkipEditorContent', '-SkipHardReferences',
               *('-CookDir=' + folder for folder in sorted(folders)))
    cooked = base / 'WindowsNoEditor'
    for path in cooked.rglob('*'):
        if path.suffix.lower() in ('.ushaderbytecode', '.utoc', '.ucas'):
            raise ValueError('不支持独立着色器库或 IoStore：' + str(path))
    return cooked


def _post_cook(mod):
    script = 'Tools/post_cook.py'
    if not RECORD or script not in RECORD.get('extra', []):
        return None
    if mod.generator != 'manual':
        raise ValueError('Cook 后处理仅适用于 manual 工程。')
    from packaging.handoff import safe_file
    path = safe_file(ROOT / script)
    source = path.read_bytes()
    # Approval is local to this SDK installation, never supplied by the project.
    approval = CACHE / 'PostCook' / (mod.name + '.sha256')
    digest = hashlib.sha256(source).hexdigest()
    if (not approval.is_file() or
            safe_file(approval, CACHE.parent).read_text(encoding='utf-8-sig').strip().lower() != digest):
        raise ValueError('未授权的构建脚本：{}。请审阅源码后将其 SHA-256 写入 {}。'.format(path, approval))
    # Compile exactly the bytes reviewed, not a second read or an adjacent .pyc.
    namespace = {'__file__': str(path), '__name__': 'post_cook'}
    exec(compile(source, str(path), 'exec'), namespace)
    if not callable(namespace.get('post_cook')):
        raise ValueError('构建脚本必须提供 post_cook(cooked, work)：' + str(path))
    return namespace['post_cook']


def check_hub_imports(mod, package, path):
    # Inspect the cooked import table, not path literals used to load the optional bridge.
    raw = path.with_suffix('.json')
    studio('json', path, '--out', raw)
    doc = read_json(raw)
    actual = {row['ObjectName'][6:] for row in doc['Imports']
              if row['ClassName'] == 'Package' and row['ObjectName'].lower().startswith('/game/')}
    required = set(mod.imports.get(package, []))
    allowed = required
    if package.endswith(('/BP_HubBridge', '/WBP_HubSettings')):
        check_implementation(doc, package)
        allowed = required.union(mod.owned)
    if not required <= actual <= allowed:
        raise ValueError('{} Cook 后硬引用不符：缺少 {}，禁止 {}'.format(
            package, sorted(required - actual), sorted(actual - allowed)))


def check_asset(mod, package, path):
    data = path.read_bytes()
    for name in FORBIDDEN:
        if name.encode() in data or name.encode('utf-16-le') in data:
            raise ValueError('{} 依赖非零售模块 {}'.format(package, name))
    if path.suffix != '.uasset':
        return
    if mod.hub:
        check_hub_imports(mod, package, path)
    else:
        for ref in mod.imports.get(package, []):
            key = '/Game/' + ref + '\0'
            if key.encode() not in data and key.encode('utf-16-le') not in data:
                raise ValueError('Cook 后未找到要求的引用：{} → {}'.format(package, ref))
        # A positive name-table hit is useful; a clean scan is not proof of dynamic dependencies.
        prefix = ('/Game/' + mod.name + '/').encode('ascii')
        for item in re.findall(re.escape(prefix) + rb'[A-Za-z0-9_+/-]+\x00', data):
            ref = item[6:-1].decode('ascii')
            if ref not in mod.owned:
                raise ValueError('{} 可能漏包：请核对 assets 中的 {}'.format(package, ref))
    if mod.starter:
        if package == mod.owned[0]:
            markers = (b'ReceiveBeginPlay', b'AddToViewport', b'RemoveFromParent')
        elif package.endswith('/WBP_Greeting'):
            markers = (b'WidgetBlueprintGeneratedClass', b'TextBlock')
        else:
            return
        for item in markers:
            if item not in data:
                raise ValueError('{} 缺少 {}'.format(package, item.decode()))


def stage_files(mod, cooked, stage):
    hashes = {}
    for package in mod.release:
        for suffix in REQUIRED + OPTIONAL:
            name = MOUNT + package + suffix
            source = cooked / name
            if not source.exists() and suffix in OPTIONAL:
                continue
            if not source.is_file() or not source.stat().st_size:
                raise ValueError('烘焙产物缺失或为空：{}，查看 {}'.format(name, mod.work / 'Cook.log'))
            if suffix in REQUIRED:
                check_asset(mod, package, source)
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(source, target)
            except OSError:
                shutil.copyfile(source, target)
            hashes[name] = sha256(target)
    return hashes


def verify_content(mod, pak, hashes):
    info = repak('info', pak)
    if 'mount point: ../../../' not in info or 'version: V11' not in info:
        raise ValueError('PAK 挂载点或版本错误：' + str(info))
    required = {MOUNT + p + ext for p in mod.release for ext in REQUIRED}
    optional = {MOUNT + p + ext for p in mod.release for ext in OPTIONAL}
    entries = repak('list', pak)
    names = set(entries)
    if len(entries) != len(names) or not required <= names <= required | optional:
        raise ValueError('清单不符，缺少 {}，多出 {}，重复 {} 项'.format(
            sorted(required - names), sorted(names - required - optional), len(entries) - len(names)))
    actual = {}
    for row in repak('hash-list', pak):
        digest, name = row.split(' ', 1)
        actual[name] = digest
    if actual != hashes or names != set(actual):
        raise ValueError('PAK 内文件与构建清单 SHA-256 不一致。')


def recipe_hash(mod):
    # File checkouts may change line endings without changing a manifest.
    return hashlib.sha256(json_text(mod.data).encode('utf-8')).hexdigest()


def verify(mod):
    report = read_json(mod.receipt)
    if report['recipe_sha256'] != recipe_hash(mod) or report['mod'] != mod.name:
        raise ValueError('清单已更改，请重新 build。')
    if sha256(mod.pak) != report['sha256']:
        raise ValueError('PAK SHA-256 与交付记录不一致：' + str(mod.pak))
    verify_content(mod, mod.pak, report['files'])
    print('验证通过：{} 个文件，V11 ../../../\n{}\nSHA-256 {}'.format(len(report['files']), mod.pak, report['sha256']))


def package(mod, source=None, target_pak=None):
    if mod.generator != 'patch':
        mod.check_sources()
    post_cook = _post_cook(mod)
    mod.work.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=mod.work) as temp:
        base = Path(temp)
        if mod.generator == 'patch':
            from packaging.patch import patch_packages
            cooked = patch_packages(mod, base, source, target_pak)
        else:
            cooked = cook(mod, base)
            if post_cook:
                post_cook(cooked, base)
        stage = base / 'stage'
        hashes = stage_files(mod, cooked, stage)
        pak = base / mod.pak.name
        repak('pack', '--mount-point', '../../../', '--version', 'V11', stage, pak)
        verify_content(mod, pak, hashes)
        report = {'mod': mod.name, 'sha256': sha256(pak), 'recipe_sha256': recipe_hash(mod),
                  'mount': '../../../', 'version': 'V11', 'overrides': mod.overrides,
                  'declarations': mod.declarations, 'files': hashes}
        if mod.generator == 'patch':
            report['patches'] = mod.data['patches']
        receipt = base / mod.receipt.name
        receipt.write_text(json_text(report), encoding='utf-8')
        pak.replace(mod.pak)
        receipt.replace(mod.receipt)
    print('已核对 {} 个包 / {} 个文件：{}\nSHA-256 {}'.format(len(mod.release), len(hashes), mod.pak, report['sha256']))
