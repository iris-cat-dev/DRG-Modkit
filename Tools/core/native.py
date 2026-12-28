"""Build one author overlay at a time in the locked, source-only Native workspace."""
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
from tempfile import NamedTemporaryFile

from core import engine
from core.context import VERSION, plain
from core.mod import json_text, sha256
from packaging.handoff import REFLECTION_FIXTURE, SOURCE, safe_file, ue_files

EDITOR = 'Plugins/DRGModkit'
DESCRIPTOR = 'DRGModkit.uplugin'
INPUTS = ('FSD.uproject', 'Config', 'Source', 'Plugins')
EXTRA = ('.py', '.csv', '.json', '.md', '.po', '.png', '.wav', '.fbx', '.obj')


def _directory(path):
    path = Path(path).absolute()
    if '..' in path.parts or path.drive.startswith('\\\\'):
        raise ValueError('需要本地工程目录：' + str(path))
    for item in (*reversed(path.parents), path):
        if not plain(item).is_dir():
            raise ValueError('不是工程目录：' + str(item))
    return path


def _regular(path):
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError('原生工作区只允许无硬链接的普通文件：' + str(path))
    return path


def _walk(path, stop=()):
    # Inspect each directory before descending: Python 3.7 rglob can follow junctions.
    if plain(path).is_dir():
        if path in stop:
            yield path
        else:
            for child in path.iterdir():
                yield from _walk(child, stop)
    else:
        yield _regular(path)


def sources(root):
    """Map project-relative names to regular files; also works on a legacy plugin root."""
    root = _directory(root)
    result = {}
    descriptor = plain(root / DESCRIPTOR)
    if descriptor.exists():
        plugin = engine.read_json(_regular(descriptor))
        modules = plugin.get('Modules') if isinstance(plugin, dict) else None
        if (not isinstance(modules, list) or len(modules) != 1 or not isinstance(modules[0], dict)
                or modules[0].get('Name') != 'DRGModkitEditor'):
            raise ValueError('插件描述只允许声明原有 DRGModkitEditor 模块：' + str(descriptor))
        result[DESCRIPTOR] = descriptor
    if not plain(root / 'Source').exists():
        return result
    for path in _walk(root / 'Source'):
        rel = path.relative_to(root)
        if any(part.startswith('.') or part.endswith((' ', '.')) or PureWindowsPath(part).is_reserved()
               or re.search(r'[\\:*?"<>|\x00-\x1f]', part) for part in rel.parts):
            raise ValueError('原生源码路径不安全：' + str(path))
        if rel.parts[:2] != ('Source', 'DRGModkitEditor'):
            if path.suffix.lower() in EXTRA:
                continue
            raise ValueError('只编译 Source/DRGModkitEditor 下的自定义源码：' + str(path))
        if path.suffix.lower() not in SOURCE:
            raise ValueError('不支持的编辑器源码类型：' + str(path))
        result[rel.as_posix()] = path
    return result


def _inputs(ue):
    # Snapshot the exact bytes to be written. Even an SDK file hidden by an override
    # participates in the base fingerprint, independently of the effective inputs.
    data = {}
    for path in ue_files(binaries=False):
        rel = safe_file(path, engine.SDK).relative_to(engine.SDK)
        if rel.parts[0] not in INPUTS and path != REFLECTION_FIXTURE:
            raise ValueError('非 UE 编译输入：' + str(path))
        data[rel.as_posix()] = path.read_bytes()
    files = {name: hashlib.sha256(value).hexdigest() for name, value in data.items()}
    build = engine.read_json(ue / 'Binaries/Win64/UE4Editor.modules')['BuildId']
    base = [VERSION, str(engine.SDK), str(ue), build,
            hashlib.sha256(json.dumps(files, sort_keys=True).encode('utf-8')).hexdigest()]
    for name, path in sources(engine.ROOT).items():
        target = EDITOR + '/' + name
        if name == DESCRIPTOR and target not in files:
            raise ValueError('SDK 缺少可覆盖的插件描述：' + target)
        data[target] = path.read_bytes()
        files[target] = hashlib.sha256(data[target]).hexdigest()
    if len({name.casefold() for name in files}) != len(files):
        raise ValueError('编辑器源码与模板存在仅大小写不同的重名路径。')
    return base, files, data


def _products(folder, files):
    roots = [folder] + [(folder / name).parent for name in files
                        if name.startswith('Plugins/') and name.endswith('.uplugin') and '/Source/' not in name]
    return {root / kind for root in roots for kind in ('Binaries', 'Intermediate')}


def _inventory(folder, state, products):
    # Never use a journal path as a write/delete target. Only match it against
    # actual entries below the owned trees; mounted inputs and recipes are excluded.
    before, previous = state.get('before', {}), state.get('files', {})
    stop = products | _products(folder, previous) | _products(folder, before)
    current, generated = {}, set()
    roots = INPUTS + ('Tools', 'Binaries', 'Intermediate')
    # Retire the former fixture only if this workspace recorded it and its hash still matches.
    if REFLECTION_FIXTURE.name in previous or REFLECTION_FIXTURE.name in before:
        roots += (REFLECTION_FIXTURE.name,)
    for root in roots:
        if not plain(folder / root).exists():
            continue
        for path in _walk(folder / root, stop):
            if path in stop:
                if not previous or not path.is_dir():
                    raise ValueError('原生缓存存在来源不明的编译输出：' + str(path))
                generated.add(path)
                continue
            name = path.relative_to(folder).as_posix()
            digest = sha256(path)
            if digest not in (previous.get(name), before.get(name)):
                raise ValueError('原生缓存有未登记或已手改的文件，拒绝覆盖：' + str(path))
            current[name] = digest
    return current, generated


def _modules(folder, generated):
    # Validate all output trees before UBT or rmtree writes through any of them.
    return {path.relative_to(folder).as_posix(): sha256(path)
            for root in generated if plain(root).exists() for path in _walk(root)
            if root.name == 'Binaries' and path.suffix.lower() in ('.modules', '.dll')}


def _invalidate(folder, generated, reset):
    for path in generated:
        if reset or path.parent == folder / EDITOR:
            shutil.rmtree(path)
    if reset:
        return
    # A different Build.cs or UCLASS set invalidates UBT's rules, source graph
    # and UHT manifest. Preserve the SDK's objects and multi-GB shared PCHs.
    build = folder / 'Intermediate/Build'
    if (build / 'BuildRules').is_dir():
        shutil.rmtree(build / 'BuildRules')
    target = build / 'Win64/FSDEditor/Development'
    for path in [build / 'SourceFileCache.bin'] + [target / name for name in (
            'Makefile.bin', 'DependencyCache.bin', 'Metadata.dat', 'FSDEditor.uhtmanifest',
            'FSDEditor.uhtpath', 'FSDEditor.deps')]:
        if path.is_file():
            path.unlink()


def _replace(folder, path, data):
    # A killed copy can leave a temp file only at the cache root, never in Source.
    with NamedTemporaryFile(dir=str(folder), delete=False) as stream:
        stream.write(data)
    Path(stream.name).replace(path)


def prepare(folder: Path, force: bool = False):
    folder = _directory(folder)
    for root in (engine.ROOT, engine.SDK):
        if root == folder or root in folder.parents or folder in root.parents:
            raise ValueError('原生缓存必须独立于 SDK 与业务工程：' + str(folder))
    project = folder / 'FSD.uproject'
    ledger = plain(folder / '.native.json')
    state = {}
    if ledger.exists():
        state = engine.read_json(_regular(ledger))
        if (not isinstance(state, dict) or not isinstance(state.get('files'), dict) or
                'FSD.uproject' not in state['files'] or not isinstance(state.get('before', {}), dict) or
                not isinstance(state.get('modules', {}), dict)):
            raise ValueError('原生缓存登记无效：' + str(ledger))
    ue = engine.engine_dir()
    base, files, data = _inputs(ue)
    products = _products(folder, files)
    current, generated = _inventory(folder, state, products)
    modules = _modules(folder, generated)
    reset = state.get('base') != base
    owner = str(engine.ROOT)
    if not reset and 'modules' in state:
        old = state['modules']
        changed = {name for name in old.keys() | modules.keys() if old.get(name) != modules.get(name)}
        reset = any(not name.startswith(EDITOR + '/') for name in changed)
        if not (force or changed) and state.get('owner') == owner and files == current == state['files']:
            try:
                engine.check_modules(ue, project=project)
                return
            except ValueError:
                reset = True

    # Invalidate success before touching inputs or outputs. Both sides of the
    # journal are valid during a partial sync, but neither authorizes a cache hit.
    pending = {'before': current, 'files': files, 'base': None if reset else base}
    _replace(folder, ledger, json_text(pending).encode('utf-8'))
    _invalidate(folder, generated, reset)
    for name in current.keys() - files.keys():
        (folder / name).unlink()
    for name, digest in files.items():
        if current.get(name) != digest:
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            _replace(folder, target, data[name])
    engine.compile_editor(project=project)
    success = {'files': files, 'base': base, 'owner': owner, 'modules': _modules(folder, products)}
    _replace(folder, ledger, json_text(success).encode('utf-8'))
