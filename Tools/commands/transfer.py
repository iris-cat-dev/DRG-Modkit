"""Collect rebuildable Mod inputs without copying the source project's runtime tree."""
import hashlib
from pathlib import Path

from core.context import VERSION, check_version, launcher, plain
from core.engine import CONTENT, ROOT, SDK, read_json
from core.mod import MEDIA, Mod, json_text, manifest_path, sha256
from core.native import DESCRIPTOR, EXTRA, sources
from packaging.handoff import EDITOR, PUBLIC, SOURCE, public_bytes, safe_file, template_files

MARKER = 'Project.json'
PLUGIN = 'Plugins/DRGModkit/'
MODULE = 'Source/DRGModkitEditor/'
EDITOR_SOURCE = PLUGIN + MODULE
EDITOR_DESCRIPTOR = PLUGIN + DESCRIPTOR
EXTRA_TYPES = EXTRA + SOURCE


def _relative(value):
    if not isinstance(value, str):
        raise ValueError('工程文件名必须是相对路径。')
    path = Path(value)
    if (not path.parts or path.anchor or '..' in path.parts or
            any(':' in part or part.endswith((' ', '.')) for part in path.parts)):
        raise ValueError('工程文件路径越界：' + value)
    return path


def marker(folder, name, check_sdk=True):
    record = read_json(safe_file(folder / MARKER, folder))
    if (not isinstance(record, dict) or record.get('id') != name or record.get('format') not in (1, 2) or
            not isinstance(record.get('empty'), bool) or not isinstance(record.get('files'), dict)):
        raise ValueError('业务工程标记或 ID 不匹配：' + str(folder))
    if check_sdk and record['format'] == 2:
        check_version(record)
    for key in ('extra', 'declarations', 'native'):
        values = record.get(key, []) if key == 'native' else record.get(key)
        if not isinstance(values, list):
            raise ValueError('工程文件清单必须是数组：' + key)
        for value in values:
            _relative(value)
    for name in record['files']:
        _relative(name)
    return record


def recipe_path(folder, record):
    return folder / ('Mod.json' if record['format'] == 2 else 'Mods/{}.json'.format(record['id']))


def media_source(folder, value):
    path = Path(value)
    if path.is_absolute():
        # new-media also accepts explicitly selected files outside the project.
        folder = Path(path.anchor)
        value = path.relative_to(folder).as_posix()
    return safe_file(folder / _relative(value), folder)


def _extras(args, previous):
    paths = set(previous.get('extra', [])) | set(args.include)
    test = 'Tests/{}/acceptance.json'.format(args.id)
    if (ROOT / test).is_file():
        paths.add(test)
    files = {}
    descriptor = DESCRIPTOR if previous.get('format') == 2 else EDITOR_DESCRIPTOR
    for rel in paths:
        path = _relative(rel)
        if path.as_posix() != descriptor and (
                path.suffix.lower() not in EXTRA_TYPES or
                path.parts[0] not in ('Inputs', 'Tests', 'Tools', 'docs', 'Plugins', 'Source') or
                any(part.startswith('.') for part in path.parts)):
            raise ValueError('不允许携带此输入；只指定工程内获授权的源码或输入文件：' + rel)
        files[path.as_posix()] = safe_file(ROOT / path)
    return files


def _input_tree(directory):
    """Do not follow directory junctions or descend into caches and build output."""
    for path in directory.iterdir():
        plain(path)
        if (path.name.lower() in ('intermediate', 'binaries', 'saved', '__pycache__', 'deriveddatacache',
                                 'dist', 'cache', '.cache', '.vs', '.git', '.pytest_cache', '.env') or
                path == ROOT / 'Tools/bin'):
            continue
        if path.is_dir():
            if path != ROOT / PLUGIN / 'Source':
                yield from _input_tree(path)
        elif path != ROOT / EDITOR_DESCRIPTOR:
            yield path


def _legacy_sources(previous, extras):
    # Compare to *this project's* original SDK, not to a newer installed SDK.
    snapshot = previous['files']
    if not snapshot:
        raise ValueError('缺少独立工程交接指纹，无法识别私改。请恢复原 Project.json 后再迁移。')
    roots = ('Source', 'Plugins', 'Tools', 'Config')
    # Older format 1 snapshots predate Tools/tests/fixtures. Check the original root file too.
    scripts = ('FSD.uproject', 'BlueprintNativeCalls.csv', 'modkit.cmd', 'Start.cmd')
    prefixes = tuple(root + '/' for root in roots)
    tracked = {key for key in snapshot if key in scripts or (
        key.startswith(prefixes) and '/Binaries/' not in key and
        key != EDITOR_DESCRIPTOR and not key.startswith(('Tools/bin/', EDITOR_SOURCE)))}
    for root in roots:
        directory = plain(ROOT / root)
        if not directory.is_dir():
            continue
        for path in _input_tree(directory):
            rel = path.relative_to(ROOT).as_posix()
            tracked.discard(rel)
            if rel in extras and (rel not in snapshot or rel in previous['extra']):
                continue
            if snapshot.get(rel) != sha256(path):
                if rel not in snapshot and root != 'Config' and path.suffix.lower() in EXTRA:
                    raise ValueError('请用 --include 明确交接额外业务输入：' + rel)
                raise ValueError('不支持迁移其他 SDK 模块或配置的私改，请先移植到共享 SDK 或独立生成器：' + rel)
    for rel in scripts:
        if rel in tracked and sha256(safe_file(ROOT / rel)) == snapshot[rel]:
            tracked.remove(rel)
    if tracked:
        raise ValueError('独立工程缺少或修改了 SDK 输入，请先恢复交接版本：' + min(tracked))

    files = sources(plain(ROOT / PLUGIN))
    custom = set(previous.get('native', [])) | set(extras)
    missing = {rel for rel in snapshot.keys() | custom
               if (rel == EDITOR_DESCRIPTOR or rel.startswith(EDITOR_SOURCE)) and rel[len(PLUGIN):] not in files}
    if missing:
        raise ValueError('无法用增量表示删除的编辑器源码，请先恢复或改为覆盖：' + min(missing))
    return {rel: path for rel, path in files.items()
            if PLUGIN + rel in custom or snapshot.get(PLUGIN + rel) != sha256(path)}


def _native_files(args, previous, extras):
    plugin = '' if previous.get('format') == 2 else PLUGIN
    if not plugin:
        native = sources(ROOT)
    elif previous:
        native = _legacy_sources(previous, extras)
    else:
        # A shared SDK is not an author's private source tree. Require explicit opt-in.
        native = {rel[len(PLUGIN):]: path for rel, path in extras.items()
                  if rel == EDITOR_DESCRIPTOR or rel.startswith(EDITOR_SOURCE)}
        if args.task != 'project-new':
            unlisted = sources(EDITOR).keys() - set(read_json(PUBLIC)['editor']) - {DESCRIPTOR} - native.keys()
            if unlisted:
                raise ValueError('需用 --include 明确交接自定义编辑器源码：' + PLUGIN + min(unlisted))
    for rel, path in list(extras.items()):
        if rel == plugin + DESCRIPTOR or (
                rel.startswith(plugin + MODULE) and path.suffix.lower() in SOURCE and rel[len(plugin):] in native):
            del extras[rel]
        elif rel.startswith(plugin + MODULE) or (rel.startswith(('Source/', 'Plugins/')) and path.suffix.lower() in SOURCE):
            raise ValueError('编辑器源码请放入对应工程的 ' + plugin + MODULE + ' 目录：' + rel)
    return native


def _manual(mod, specs, record, files):
    for package in mod.release:
        asset = CONTENT / (package + '.uasset')
        files[asset.relative_to(ROOT).as_posix()] = safe_file(asset)
    mod.check_sources(declarations=False)
    supplied = set()
    for index, spec in enumerate(specs, 1):
        source = safe_file(ROOT / spec)
        data = read_json(source)
        assets = data.get('assets') if isinstance(data, dict) else None
        if (source.suffix.lower() != '.json' or not isinstance(assets, list) or
                not all(isinstance(item, dict) and isinstance(item.get('path'), str) for item in assets)):
            raise ValueError('请提供可重建的虚拟声明 JSON：' + spec)
        supplied.update(item['path'] for item in assets)
        dest = 'Inputs/{}/Virtual-{}.json'.format(mod.name, index)
        if dest in files and files[dest] != source:
            raise ValueError('声明与额外输入重名：' + dest)
        files[dest] = source
        record['declarations'].append(dest)
    if supplied != {'/Game/' + name for name in mod.declarations}:
        raise ValueError('手改工程请用 --virtual 传入与 declarations 对应的可重建声明 JSON，不交接占位资产。')


def _business_files(args, previous, record, files):
    path = manifest_path(args.id)
    if previous.get('empty') and not path.exists() and args.task == 'project-migrate':
        record['empty'] = True
        return
    mod = Mod(args.id, path=safe_file(path))
    recipe = dict(mod.data)
    if mod.generator == 'manual':
        _manual(mod, args.virtual or previous.get('declarations', []), record, files)
    elif args.virtual:
        raise ValueError('--virtual 仅适用于 manual 配方。')
    elif mod.generator != 'patch':
        # Do not discard edits by exporting only the recipe of a generated asset.
        state = mod.work / 'generated.json'
        generated = read_json(safe_file(state)) if state.is_file() else {}
        if not isinstance(generated, dict):
            raise ValueError('生成记录无效，无法排除手改资产：' + str(state))
        for package in mod.owned:
            asset = CONTENT / (package + '.uasset')
            if asset.exists() and sha256(safe_file(asset)) != generated.get(asset.name):
                raise ValueError('发现手改或未知来源的资产，先改 manual 再交接：' + package)
        if mod.generator == 'media':
            for kind in MEDIA.keys() & recipe.keys():
                source = media_source(ROOT, recipe[kind])
                dest = 'Inputs/{}/{}'.format(mod.name, source.name)
                if dest in files and files[dest] != source:
                    raise ValueError('媒体源与额外输入重名：' + dest)
                files[dest] = source
                recipe[kind] = dest
    files[recipe_path(Path(), record).as_posix()] = json_text(recipe).encode('utf-8')
    return mod.generator


def _local_inputs(name, generator, files):
    # Only migrate these files locally. Never add them to the export opt-in list or Mod.json.
    existing = {Path(rel): source for rel, source in files.items()}
    for top in ('Inputs', 'Tests', 'Content'):
        if top == 'Content' and generator != 'manual':
            continue
        directory = plain(plain(ROOT / top) / name)
        if not directory.is_dir():
            continue
        for path in _input_tree(directory):
            suffix = path.suffix.lower()
            if top == 'Content':
                if suffix not in ('.uasset', '.umap'):
                    continue
            elif (path.name.lower().startswith('.env') or
                  suffix in ('.pak', '.sav', '.dll', '.exe', '.pdb', '.pyc', '.pyo', '.log', '.tmp', '.cache')):
                continue
            rel = path.relative_to(ROOT)
            if rel in existing:
                if existing[rel] != path:
                    raise ValueError('迁移输入与重定位后的文件重名，请先改名：' + str(rel))
                continue
            files[rel.as_posix()] = safe_file(path)
            print('仅本机迁移，未列入发布或导出：' + rel.as_posix())


def materialize(folder, args, previous, target=None):
    record = {'format': 1 if args.standalone else 2, 'id': args.id, 'empty': False, 'extra': [], 'declarations': []}
    native = {}
    if args.task == 'project-new' and not args.from_current:
        files = {}
        record['empty'] = args.empty
        if not args.empty:
            recipe = {'generator': 'starter', 'entry': args.entry, 'message': args.message}
            files[recipe_path(Path(), record).as_posix()] = json_text(recipe).encode('utf-8')
    else:
        files = _extras(args, previous)
        native = _native_files(args, previous, files)
        record['extra'] = sorted(files)
        generator = _business_files(args, previous, record, files)
        if args.task == 'project-migrate':
            _local_inputs(args.id, generator, files)
    if args.standalone:
        public = {path.relative_to(SDK).as_posix(): safe_file(path, SDK) for path in template_files()
                  if SDK / 'dist' not in path.parents}
        conflicts = public.keys() & files.keys()
        if conflicts:
            raise ValueError('业务文件与模板重名：' + min(conflicts))
        public.update(files)
        files = public
        if native:
            files.update({PLUGIN + rel: path for rel, path in native.items()})
            record['native'] = sorted(PLUGIN + rel for rel in native)
            record['compileRequired'] = True
    else:
        record.update(sdk=VERSION, engine='4.27.2')
        files.update(native)
        files['modkit.cmd'] = launcher(folder=target)
    hashes = record['files'] = {}
    for name, source in sorted(files.items()):
        dest = folder / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(source, bytes):
            data = source
        else:
            data = source.read_bytes() if args.task == 'project-migrate' else public_bytes(source)
        with dest.open('xb') as stream:
            stream.write(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    (folder / MARKER).write_text(json_text(record), encoding='utf-8')
    if native:
        print('交接自定义编辑器源码 {} 项；首次运行前请在目标工程执行 modkit.cmd compile。'.format(len(native)))
