"""Author projects live outside Saved, never hard-link writable SDK files."""
import hashlib
from pathlib import Path
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from core.engine import CONTENT, DIST, ROOT, check_modules, engine_dir, exclusive, read_json
from core.mod import ENTRIES, MEDIA, Mod, json_text, manifest_path, sha256
from packaging.handoff import EDITOR, SOURCE, public_bytes, require_template, safe_file, template_files

MARKER = 'Project.json'
EXTRA_TYPES = {'.cpp', '.cs', '.h', '.inl', '.py', '.csv', '.json', '.md', '.po', '.png', '.wav', '.fbx', '.obj'}


def _base(args):
    return (args.root or ROOT.parent / 'DRG-Projects').resolve()


def _marker(directory, name):
    record = read_json(safe_file(directory / MARKER, directory))
    if not isinstance(record, dict) or record.get('id') != name or record.get('format') != 1:
        raise ValueError('业务工程标记或 ID 不匹配：' + str(directory))
    return record


def _list(args):
    base = _base(args)
    projects = []
    if base.is_dir():
        for root in sorted(base.iterdir()):
            if (root / MARKER).is_file() and not root.is_symlink():
                _marker(root, root.name)
                projects.append({'id': root.name, 'path': str(root), 'recipe': (root / 'Mods' / (root.name + '.json')).is_file()})
    print(json_text(projects), end='')


def _doctor(args):
    manifest_path(args.id)
    folder = ROOT if not args.root and (ROOT / MARKER).exists() else _base(args) / args.id
    record = _marker(folder, args.id)
    for required in ('FSD.uproject', 'Tools/modkit.py', 'modkit.cmd', 'Tools/packaging/Template.json'):
        safe_file(folder / required, folder)
    if not record['empty'] or (folder / 'Mods' / (args.id + '.json')).exists():
        safe_file(folder / 'Mods' / (args.id + '.json'), folder)
        if folder == ROOT:
            mod = Mod(args.id)
            if mod.generator == 'manual':
                for package in mod.release:
                    safe_file(CONTENT / (package + '.uasset'))
            if mod.generator == 'media':
                for kind in MEDIA.keys() & mod.data.keys():
                    safe_file(ROOT / mod.data[kind])
    for key in ('extra', 'declarations'):
        for rel in record[key]:
            safe_file(folder / rel, folder)
    with_hash = record.get('files', {})
    if args.frozen and not with_hash:
        raise ValueError('没有交接文件指纹。')
    for name, digest in with_hash.items():
        source = safe_file(folder / name, folder)
        if args.frozen and sha256(source) != digest:
            raise ValueError('文件与交接版本不一致：' + name)
    if folder == ROOT:
        check_modules(engine_dir())
    print('工程：{}\n交接记录：{} 项；{}。'.format(folder, len(with_hash), '已核对文件哈希' if args.frozen else '未比较哈希'))
    for spec in record['declarations']:
        print('手改工程首次构建前：modkit.cmd virtual "{}"'.format(spec))
    if record['empty'] and not (folder / 'Mods' / (args.id + '.json')).is_file():
        print('空工程，请先创建配方：' + args.id)


def _extras(args, record):
    paths = set(record['extra']) | set(args.include)
    test = 'Tests/{}/acceptance.json'.format(args.id)
    if (ROOT / test).is_file():
        paths.add(test)
    for rel in paths:
        p = Path(rel)
        if (p.is_absolute() or p.drive or '..' in p.parts or p.suffix.lower() not in EXTRA_TYPES or
                p.parts[0] not in ('Inputs', 'Tests', 'Tools', 'docs', 'Plugins', 'Source') or
                any(part.startswith('.') or ':' in part for part in p.parts)):
            raise ValueError('不允许携带此输入；只指定工程内获授权的源码或输入文件：' + rel)
        safe_file(ROOT / p)
    return sorted(Path(p).as_posix() for p in paths)


def _business_files(args, record):
    mod = Mod(args.id)
    record['empty'] = False
    record['extra'] = _extras(args, record)
    files = {name: ROOT / name for name in record['extra']}
    recipe = dict(mod.data)
    record['declarations'] = []
    if mod.generator == 'manual':
        mod.check_sources()
        for package in mod.release:
            asset = CONTENT / (package + '.uasset')
            files[asset.relative_to(ROOT).as_posix()] = safe_file(asset)
        specs = args.virtual or record.get('specs', [])
        supplied = set()
        for index, spec in enumerate(specs):
            src = safe_file(ROOT / spec)
            declarations = read_json(src)['assets']
            supplied.update(item['path'] for item in declarations)
            dest = 'Inputs/{}/Virtual-{}.json'.format(mod.name, index + 1)
            files[dest] = src
            record['declarations'].append(dest)
        if supplied != {'/Game/' + name for name in mod.declarations}:
            raise ValueError('手改工程请用 --virtual 传入与 declarations 对应的可重建声明 JSON，不交接占位资产。')
    elif mod.generator != 'patch':
        # Generated assets must be reproducible. Do not discard edits by exporting only their recipe.
        state = mod.work / 'generated.json'
        previous = read_json(state) if state.is_file() else {}
        for package in mod.owned:
            path = CONTENT / (package + '.uasset')
            if path.exists() and sha256(safe_file(path)) != previous.get(path.name):
                raise ValueError('发现手改或未知来源的资产，先改 manual 再交接：' + package)
        if mod.generator == 'media':
            for kind in MEDIA.keys() & recipe.keys():
                source = ROOT / recipe[kind]
                if not source.is_file() or source.is_symlink():
                    raise ValueError('缺少可移植媒体源文件：' + str(source))
                dest = 'Inputs/{}/{}'.format(mod.name, source.name)
                files[dest] = source
                recipe[kind] = dest
    files['Mods/' + mod.path.name] = json_text(recipe).encode('utf-8')
    return files


def _materialize(folder, args, creating):
    record = {'format': 1, 'id': args.id, 'empty': False, 'extra': [], 'declarations': []}
    if (ROOT / MARKER).exists():
        previous = _marker(ROOT, args.id)
        record['extra'] = previous['extra']
        record['specs'] = previous['declarations']
    if not creating or args.from_current:
        inputs = _business_files(args, record)
    elif args.empty:
        record['empty'] = True
        inputs = {}
    else:
        recipe = {'generator': 'starter', 'entry': args.entry, 'message': args.message}
        inputs = {'Mods/{}.json'.format(args.id): json_text(recipe).encode('utf-8')}
    record.pop('specs', None)
    # A custom compiled commandlet is only usable if its corresponding source is handed off too.
    public = {p.relative_to(ROOT).as_posix(): safe_file(p) for p in template_files() if DIST not in p.parents}
    if not creating:
        for path in (EDITOR / 'Source').rglob('*'):
            rel = path.relative_to(ROOT).as_posix()
            if path.suffix in SOURCE and rel not in public and rel not in inputs:
                raise ValueError('需用 --include 明确交接自定义编辑器源码：' + rel)
    for rel in public.keys() & inputs.keys():
        if not rel.startswith('Mods/'):
            raise ValueError('业务文件与模板重名：' + rel)
    public.update(inputs)
    hashes = record['files'] = {}
    for name, source in sorted(public.items()):
        dest = folder / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = source if isinstance(source, bytes) else public_bytes(source)
        dest.write_bytes(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    (folder / MARKER).write_text(json_text(record), encoding='utf-8')


def _create(args):
    manifest_path(args.id)
    base = _base(args)
    target = base / args.id
    if (target.exists() or target == ROOT or ROOT in target.parents or
            any(part.lower() == 'saved' for part in base.parts) or
            any((parent / 'FSD.uproject').exists() for parent in (base, *base.parents))):
        raise ValueError('工程必须在当前工程之外且目录尚不存在：' + str(target))
    if not args.from_current and (manifest_path(args.id).exists() or not args.message.strip()):
        raise ValueError('已有配方请使用 --from-current，问候语不可为空。')
    if not args.from_current and (args.include or args.virtual):
        raise ValueError('--include 和 --virtual 只用于迁移现有配方。')
    with exclusive():
        require_template()
        check_modules(engine_dir())
        base.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=base) as temp:
            staging = Path(temp) / 'project'
            _materialize(staging, args, True)
            staging.rename(target)
    print('已创建独立工程：', target)


def _export(args):
    manifest_path(args.id)
    dest = (args.out or DIST / (args.id + '-source.zip')).absolute()
    if dest.suffix.lower() != '.zip' or dest.exists():
        raise ValueError('请指定尚不存在的 .zip：' + str(dest))
    with exclusive():
        check_modules(engine_dir())
        dest.parent.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            stage = Path(tmp) / args.id
            _materialize(stage, args, False)
            archive = Path(tmp) / 'source.zip'
            with ZipFile(archive, 'x', compression=ZIP_DEFLATED) as out:
                for path in sorted(stage.rglob('*')):
                    if path.is_file():
                        out.write(path, path.relative_to(tmp).as_posix())
            archive.rename(dest)
    print('源码包：{}\nSHA-256 {}'.format(dest, sha256(dest)))


def register(commands):
    for task, handler, help_text in (
        ('project-new', _create, '在工程外创建独立 FSD 工程，默认带同名问候配方'),
        ('project-list', _list, '列出工程集中的独立工程'),
        ('project-doctor', _doctor, '核对独立工程输入、交接文件与可选指纹'),
        ('project-export', _export, '从当前工程导出单个 Mod 的可重建源码 ZIP')):
        parser = commands.add_parser(task, help=help_text)
        parser.set_defaults(handler=handler)
        if handler != _list:
            parser.add_argument('id')
        if handler != _export:
            parser.add_argument('--root', type=Path, help='工程集的上层目录，默认 ../DRG-Projects')
        if handler in (_create, _export):
            parser.add_argument('--include', action='append', default=[], help='明确携带额外业务输入或源码（相对路径，可重复）')
            parser.add_argument('--virtual', action='append', default=[], help='manual 声明重建 JSON（可重复）')
        if handler == _create:
            mode = parser.add_mutually_exclusive_group()
            mode.add_argument('--from-current', action='store_true', help='迁移当前同名配方及其输入，不修改原件')
            mode.add_argument('--empty', action='store_true', help='不生成默认问候配方')
            parser.add_argument('--entry', choices=ENTRIES, default='InitCave')
            parser.add_argument('--message', default='Rock and Stone!')
        if handler == _doctor:
            parser.add_argument('--frozen', action='store_true', help='所有快照文件必须与创建或导出时一致')
        if handler == _export:
            parser.add_argument('--out', type=Path, help='不覆盖已有 ZIP 文件')
