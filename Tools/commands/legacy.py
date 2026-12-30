"""Import an author's uncooked files by the exact package list of an older release."""
from argparse import Namespace
from pathlib import Path
import shutil
import struct
import tempfile

from analysis.assets import package_file
from analysis.diff import Snapshot, check_entry, package_name
from commands.project import _absolute, _doctor
from commands.transfer import MARKER, marker, materialize
from core.context import PROJECTS, plain
from core.engine import CACHE, SDK
from core.mod import HUB_ROOTS, Mod, check_id, json_text, sha256
from core.pak import MOUNT, REQUIRED

# Only archive authoring media. Not an extension wildcard for configs, scripts or Cook output.
MEDIA = {'.' + ext: group for group, extensions in (
    ('Textures', 'png jpg jpeg bmp tga tif tiff dds exr hdr webp svg'),
    ('Artwork', 'psd psb kra xcf ai clip'),
    ('Models', 'fbx obj mtl gltf glb blend max ma mb ztl stl dae abc usd usda usdc usdz'),
    ('Animations', 'bvh vmd anim'),
    ('Audio', 'wav ogg flac mp3 aif aiff m4a opus'),
    ('Video', 'mov mp4 avi webm'),
    ('Fonts', 'ttf otf')) for ext in extensions.split()}


def register(commands):
    parser = commands.add_parser('legacy-import', help='按旧业务 PAK 清点同路径编辑器资产和原始素材，默认只预览 JSON')
    parser.set_defaults(handler=legacy_import)
    parser.add_argument('id', help='保留旧 Mod 包根的大小写；纯覆盖包选独立工程 ID')
    parser.add_argument('--content', type=Path, required=True, help='原作者 UE4 编辑器 Content 目录，不能用 Cook 输出')
    parser.add_argument('--pak', type=Path, required=True, help='自己旧版的独立业务 PAK，只读')
    parser.add_argument('--raw', type=Path, help='获授权的原始素材目录，按类型归档到本机 Inputs')
    parser.add_argument('--rename', action='append', default=[], metavar='REL=NAME',
                        help='仅重命名素材副本：相对 --raw 的路径=同扩展名新文件名，可重复')
    parser.add_argument('--override', action='append', default=[], metavar='/Game/PATH',
                        help='批准旧包中的一项根外发布路径，可重复；应用前须逐项确认')
    parser.add_argument('--root', type=Path, default=PROJECTS, help='新轻量工程的父目录')
    parser.add_argument('--apply', action='store_true', help='在新目录创建工程并校验快照，永不合并或覆盖')


def _local(path):
    if path.drive.startswith('\\\\') or (path.drive and not path.is_absolute()):
        raise ValueError('请指定本地路径：' + str(path))
    for part in path.parts:
        if part not in (path.anchor, '..'):
            check_entry(part)
    return _absolute(path)


def _regular(path):
    if not plain(path).is_file() or path.stat().st_nlink != 1:
        raise ValueError('缺少文件或不是无链接的普通文件：' + str(path))
    return path


def _target(args, inputs):
    base = _local(args.root)
    target = plain(base / args.id)
    if (target.exists() or any(folder in target.parents for folder in (*inputs, SDK, CACHE.parent)) or
            any(p.name.lower() == 'saved' or (p / MARKER).exists() or any(p.glob('*.uproject'))
                for p in target.parents)):
        raise ValueError('请在输入、SDK、缓存和已有工程外选择尚不存在的工程目录：' + str(target))
    return target


def _editor_asset(path):
    # UE4 FPackageFileSummary, optimized (GUID, int32) custom versions. Do not infer
    # uncooked status from the extension, directory name or absence of a .uexp.
    size = path.stat().st_size
    with path.open('rb') as stream:
        def fields(fmt):
            record = struct.Struct('<' + fmt)
            data = stream.read(record.size)
            if len(data) != record.size:
                raise ValueError('编辑器包头截断：' + str(path))
            return record.unpack(data)

        tag, legacy, _, version, licensee, count = fields('I5i')
        if (tag != 0x9e2a83c1 or legacy not in (-7, -6) or not 214 <= version <= 522 or
                licensee or not 0 <= count <= (size - 32) // 20):
            raise ValueError('需要有版本的 UE4 编辑器源包，不接受 Cook 或未知格式：' + str(path))
        stream.seek(count * 20, 1)
        header, length = fields('ii')
        folder_bytes = length if length >= 0 else -2 * length
        if not stream.tell() + folder_bytes + 12 <= header < size:
            raise ValueError('包头越界或缺少内嵌导出数据：' + str(path))
        stream.seek(folder_bytes, 1)
        flags, names, offset = fields('Iii')
        # PKG_FilterEditorOnly, ContainsMap, UnversionedProperties and Cooked.
        if flags & (0x80000000 | 0x20000 | 0x2000 | 0x200) or names <= 0 or not stream.tell() <= offset < header:
            raise ValueError('不是可迁移的编辑器资产（Cook、地图或无效包头）：' + str(path))
    if Mod._virtual(path):
        raise ValueError('不能将虚拟声明作为发布资产：' + str(path))


def _recipe(name, baseline):
    assets, overrides = [], []
    for entry in baseline.entries:
        package = package_name(entry)
        if not package or not package.startswith('/Game/') or entry.endswith('.umap'):
            raise ValueError('旧包有 manual 不支持的条目，请先核实是否独立业务 PAK：' + entry)
    for package in sorted(baseline.packages):
        stem = package_file(package)
        if any(stem + ext not in baseline.entries for ext in REQUIRED):
            raise ValueError('旧业务包缺少配对的 .uasset/.uexp：' + package)
        relative = stem[len(MOUNT):]
        root, sep, asset = relative.partition('/')
        if not sep or root.lower() in HUB_ROOTS or (root.lower() == name.lower() and root != name):
            raise ValueError('包根、大小写或 Mod Hub 保留路径不符合 manual 规则：' + package)
        if root == name:
            assets.append(asset)
        else:
            overrides.append(relative)
    return {'generator': 'manual', 'assets': assets, 'overrides': overrides, 'declarations': [], 'imports': {}}


def _editors(content, baseline, issues):
    rows = []
    directories = {}
    for package in sorted(baseline.packages):
        relative = package[len('/Game/'):] + '.uasset'
        file = content
        try:
            for part in relative.split('/'):
                if file not in directories:
                    directories[file] = {p.name for p in file.iterdir()}
                if part not in directories[file]:
                    raise ValueError('找不到同路径同大小写的源资产：' + relative)
                file = plain(file / part)
            _editor_asset(_regular(file))
            digest = sha256(file)
            if digest == baseline.entries[MOUNT + relative]:
                raise ValueError('源文件与旧 PAK 中的 Cook 包头相同：' + relative)
            rows.append({'source': relative, 'destination': 'Content/' + relative, 'sha256': digest})
        except (OSError, ValueError) as error:
            issues.append(str(error))
    return rows


def _renames(values):
    names = {}
    for value in values:
        source, _, name = value.rpartition('=')
        check_entry(source)
        check_entry(name)
        if (source in names or '/' in name or name.startswith('.') or
                Path(name).suffix.lower() != Path(source).suffix.lower()):
            raise ValueError('每份素材只能指定一次同扩展名的新文件名，不含目录：' + value)
        names[source] = name
    return names


def _media_files(folder):
    for child in sorted(folder.iterdir()):
        check_entry(child.name)
        if plain(child).is_dir():
            if not child.name.startswith('.'):
                yield from _media_files(child)
        else:
            yield _regular(child)


def _media(raw, renames, archive, issues):
    rows, skipped = [], []
    for file in _media_files(raw) if raw else ():
        source = file.relative_to(raw).as_posix()
        group = MEDIA.get(file.suffix.lower())
        if not group or file.name.startswith('.'):
            skipped.append(source)
            continue
        name = renames.get(source, file.name)
        rows.append({'source': source, 'destination': archive + group + '/' + name, 'sha256': sha256(file)})
    if raw and not rows:
        issues.append('--raw 中没有支持的原始素材。')
    for unused in sorted(renames.keys() - {row['source'] for row in rows}):
        issues.append('--rename 未匹配可归档的原始素材：' + unused)
    # Prefer an explicit semantic name even if the unrenamed duplicate sorts first.
    canonical, destinations = {}, {}
    for row in sorted(rows, key=lambda r: (r['source'] not in renames, r['source'])):
        other = destinations.setdefault(row['destination'].casefold(), row)
        if other['sha256'] != row['sha256']:
            issues.append('同名不同内容，请用 --rename 区分：{}、{}'.format(other['source'], row['source']))
        first = canonical.setdefault(row['sha256'], row)
        if first is not row:
            if row['source'] in renames and row['destination'] != first['destination']:
                issues.append('相同内容指定了不同归档名：{}、{}'.format(first['source'], row['source']))
            row.update(destination=first['destination'], duplicateOf=first['source'])
    return rows, skipped


def _create(target, baseline, content, raw, inventory, ledger):
    base = target.parent
    base.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=base) as folder:
        stage = Path(folder) / target.name
        empty = Namespace(task='project-new', id=target.name, standalone=False, from_current=False, empty=True)
        materialize(stage, empty, {}, target)
        record = marker(stage, target.name)
        record['empty'] = False
        for root, rows in ((content, inventory['editors']), (raw, inventory['media'])):
            for row in rows:
                if 'duplicateOf' in row:
                    continue
                dest = stage / row['destination']
                dest.parent.mkdir(parents=True, exist_ok=True)
                source = _regular(_absolute(root / row['source']))
                with source.open('rb') as src, dest.open('xb') as dst:
                    shutil.copyfileobj(src, dst)
                record['files'][row['destination']] = row['sha256']
        for name, data in (('Mod.json', inventory['recipe']), (ledger, inventory)):
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open('x', encoding='utf-8') as out:
                out.write(json_text(data))
            record['files'][name] = sha256(dest)
        (stage / MARKER).write_text(json_text(record), encoding='utf-8')
        _doctor(Namespace(id=target.name, root=stage.parent, frozen=True))
        baseline.check_unchanged()
        if plain(_absolute(target)).exists():
            raise ValueError('目标工程已存在：' + str(target))
        stage.rename(target)


def legacy_import(args):
    check_id(args.id)
    content = _local(args.content)
    raw = _local(args.raw) if args.raw else None
    inputs = [content] + ([raw] if raw else [])
    if any(not p.is_dir() or not p.name for p in inputs):
        raise ValueError('--content 和 --raw 需要本地非根目录。')
    target = _target(args, inputs)
    pak = _regular(_local(args.pak))
    if pak.suffix.lower() != '.pak':
        raise ValueError('--pak 必须是旧版独立业务 PAK。')
    baseline = Snapshot(pak)
    recipe = _recipe(args.id, baseline)
    external = {'/Game/' + p for p in recipe['overrides']}
    approved = set(args.override)
    if approved - external:
        raise ValueError('不是旧包的根外发布项：' + min(approved - external))
    issues = []
    archive = 'Inputs/{}/Legacy/'.format(args.id)
    ledger = archive + 'Inventory.json'
    editors = _editors(content, baseline, issues)
    media, skipped = _media(raw, _renames(args.rename), archive, issues)
    inventory = {'format': 1, 'id': args.id, 'recipe': recipe,
                 'baseline': {'file': pak.name, 'sha256': baseline.source['sha256'],
                              'mount': baseline.source['mount'], 'entries': dict(sorted(baseline.entries.items()))},
                 'editors': editors, 'media': media, 'skipped': skipped}
    pending = sorted(external - approved)
    if not args.apply or issues or pending:
        print(json_text(dict(inventory, target=str(target), pendingOverrides=pending, issues=issues)), end='')
        if issues:
            raise ValueError('旧工程清点有 {} 项问题，见 issues；未创建工程。'.format(len(issues)))
        if not args.apply:
            return
        raise ValueError('请核对 pendingOverrides 后逐项传 --override /Game/包名。')
    _create(target, baseline, content, raw, inventory, ledger)
    print('已创建轻量工程：{}\n迁移清单：{}\n未改写资产或素材引用。请在新工程内先查 refs，再 pack、verify。'.format(
        target, target / ledger))
