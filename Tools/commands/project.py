"""Create, migrate and inspect author projects outside the shared SDK."""
from contextlib import nullcontext
import os
from pathlib import Path
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from commands.transfer import MARKER, marker, materialize, media_source, recipe_path
from core.context import PROJECTS, plain
from core.engine import DIST, ROOT, SDK, WORK, check_modules, engine_dir, exclusive
from core.mod import ENTRIES, MEDIA, Mod, json_text, manifest_path, sha256
from core.native import sources
from packaging.handoff import require_template, safe_file


def _absolute(path):
    # Check each ancestor before resolving '..'; resolve() alone can hide junctions.
    path = path.absolute()
    for part in reversed((path, *path.parents)):
        plain(part)
    return Path(os.path.abspath(str(path)))


def _base(args):
    return _absolute(args.root or PROJECTS)


def _list(args):
    base = _base(args)
    projects = []
    if base.is_dir():
        for root in sorted(base.iterdir()):
            if not (root / MARKER).is_file():
                continue
            record = marker(plain(root), root.name, check_sdk=False)
            projects.append({'id': root.name, 'path': str(root), 'format': record['format'],
                             'sdk': record.get('sdk'), 'recipe': recipe_path(root, record).is_file()})
    print(json_text(projects), end='')


def _doctor(args):
    manifest_path(args.id)
    folder = ROOT if not args.root and (ROOT / MARKER).exists() else plain(_base(args) / args.id)
    record = marker(folder, args.id)
    safe_file(folder / 'modkit.cmd', folder)
    if record['format'] == 1:
        for required in ('FSD.uproject', 'Tools/modkit.py', 'Tools/packaging/Template.json'):
            safe_file(folder / required, folder)
    else:
        sources(folder)
    recipe = recipe_path(folder, record)
    if not record['empty'] or recipe.exists():
        mod = Mod(args.id, path=safe_file(recipe, folder))
        if mod.generator == 'manual':
            for package in mod.release:
                safe_file(folder / 'Content' / (package + '.uasset'), folder)
        if mod.generator == 'media':
            for kind in MEDIA.keys() & mod.data.keys():
                media_source(folder, mod.data[kind])
    for key in ('extra', 'declarations', 'native'):
        for rel in record.get(key, []):
            safe_file(folder / rel, folder)
    hashes = record['files']
    if args.frozen and not hashes:
        raise ValueError('没有交接文件指纹。')
    for name, digest in hashes.items():
        source = safe_file(folder / name, folder)
        if args.frozen and sha256(source) != digest:
            raise ValueError('文件与交接版本不一致：' + name)
    if folder == ROOT and not args.frozen:
        project = folder if record['format'] == 1 else SDK
        check_modules(engine_dir(), project / 'FSD.uproject')
    print('工程：{}\n交接记录：{} 项；{}。'.format(folder, len(hashes), '已核对文件哈希' if args.frozen else '未比较哈希'))
    if record.get('compileRequired'):
        print('自定义编辑器模块需先重编：modkit.cmd compile')
    for spec in record['declarations']:
        print('手改工程首次构建前：modkit.cmd virtual "{}"'.format(spec))
    if record['empty'] and not recipe.is_file():
        print('空工程，请先创建配方：' + args.id)


def _create(args):
    recipe = manifest_path(args.id)
    base = _base(args)
    target = plain(base / args.id)
    if (target.exists() or target in (SDK, ROOT) or SDK in target.parents or ROOT in target.parents or
            any(part.lower() == 'saved' for part in base.parts) or
            any((parent / 'FSD.uproject').exists() or (parent / MARKER).exists() for parent in target.parents)):
        raise ValueError('工程必须在当前工程之外且目录尚不存在：' + str(target))
    previous = {}
    if args.task == 'project-migrate':
        if (SDK / MARKER).exists():
            raise ValueError('请从公共 SDK 运行 --project 旧工程目录 project-migrate --root 新工程集，不能绑定旧工程内的 SDK。')
        previous = marker(ROOT, args.id)
        if previous['format'] != 1:
            raise ValueError('project-migrate 仅迁移 format 1 独立工程，请用 --project 指定原工程。')
        if (WORK / 'Editor.lock').exists():
            raise ValueError('原工程正在使用，请结束构建并关闭编辑器后再迁移。')
    else:
        if (ROOT / MARKER).exists():
            raise ValueError('请从公共工具包创建工程；迁移旧工程请用 project-migrate。')
        if not args.from_current and (recipe.exists() or not args.message.strip()):
            raise ValueError('已有配方请使用 --from-current，问候语不可为空。')
        if not args.from_current and (args.include or args.virtual):
            raise ValueError('--include 和 --virtual 只用于迁移现有配方。')
    # Migration never creates a lock, cache or any other file in the original project.
    with exclusive() if not previous and (args.standalone or args.from_current) else nullcontext():
        if args.standalone:
            require_template()
            check_modules(engine_dir(), SDK / 'FSD.uproject')
        base.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=base) as temp:
            staging = Path(temp) / 'project'
            materialize(staging, args, previous, target)
            staging.rename(target)
    print('已创建{}工程：{}'.format('独立' if args.standalone else '轻量', target))


def _export(args):
    manifest_path(args.id)
    dest = _absolute(args.out or DIST / (args.id + '-source.zip'))
    if dest.suffix.lower() != '.zip' or dest.exists():
        raise ValueError('请指定尚不存在的 .zip：' + str(dest))
    previous = marker(ROOT, args.id) if (ROOT / MARKER).exists() else {}
    with exclusive():
        if args.standalone:
            if not (SDK / MARKER).exists():
                require_template()
            check_modules(engine_dir(), SDK / 'FSD.uproject')
        dest.parent.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            stage = Path(tmp) / args.id
            materialize(stage, args, previous)
            archive = Path(tmp) / 'source.zip'
            with ZipFile(archive, 'x', compression=ZIP_DEFLATED) as out:
                for path in sorted(stage.rglob('*')):
                    if path.is_file():
                        out.write(path, path.relative_to(tmp).as_posix())
            archive.rename(dest)
    print('源码包：{}\nSHA-256 {}'.format(dest, sha256(dest)))


def register(commands):
    for task, handler, help_text in (
        ('project-new', _create, '在工程外创建轻量工程，默认带同名问候配方'),
        ('project-migrate', _create, '从旧独立工程复制业务输入和编辑器源码增量，不改原件'),
        ('project-list', _list, '列出工程集中的轻量与独立工程'),
        ('project-doctor', _doctor, '核对工程输入、SDK 版本、交接文件与可选指纹'),
        ('project-export', _export, '导出单个 Mod 的可重建源码 ZIP，默认不含 SDK')):
        parser = commands.add_parser(task, help=help_text, aliases=['export'] if handler == _export else [])
        parser.set_defaults(handler=handler, standalone=False)
        if handler != _list:
            parser.add_argument('id')
        if handler != _export:
            parser.add_argument('--root', type=Path, required=task == 'project-migrate', help='工程集父目录，迁移时必填')
        if handler in (_create, _export):
            parser.add_argument('--include', action='append', default=[], help='明确携带额外业务输入或源码（相对路径，可重复）')
            parser.add_argument('--virtual', action='append', default=[], help='manual 声明重建 JSON（可重复）')
            if task != 'project-migrate':
                parser.add_argument('--standalone', action='store_true', help='携带完整 SDK，生成可独立开发的工程')
        if task == 'project-new':
            mode = parser.add_mutually_exclusive_group()
            mode.add_argument('--from-current', action='store_true', help='迁移当前同名配方及其输入，不修改原件')
            mode.add_argument('--empty', action='store_true', help='不生成默认问候配方')
            parser.add_argument('--entry', choices=ENTRIES, default='InitCave')
            parser.add_argument('--message', default='Rock and Stone!')
        if handler == _doctor:
            parser.add_argument('--frozen', action='store_true', help='所有快照文件必须与创建或导出时一致')
        if handler == _export:
            parser.add_argument('--out', type=Path, help='不覆盖已有 ZIP 文件')
