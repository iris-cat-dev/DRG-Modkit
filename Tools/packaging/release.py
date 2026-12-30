"""Immutable local releases. Only the one-PAK ZIP is meant for players."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
import zlib

from core.engine import ROOT
from core.mod import DEVICE, Mod, json_text, manifest_path, packages, sha256
from packaging.pack import recipe_hash, verify_content

RELEASES = ROOT / 'Releases'
BACKUPS = ROOT / 'ReleaseBackups'
RESTORES = ROOT / 'ReleaseRestores'
VERSION = re.compile(r'(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}')
NOTES = ['Description.zh.md', 'Description.en.md', 'Changelog.md']
INDEX = 'Release.json'


def _plain(path):
    # Python 3.7 on Windows doesn't classify directory junctions as symlinks.
    if os.name == 'nt':
        import ctypes
        attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
        if attrs == -1:
            raise OSError('无法读取属性：' + str(path))
        linked = attrs & 0x400
    else:
        linked = path.is_symlink()
    if linked:
        raise ValueError('发布路径禁止链接或重解析点：' + str(path))
    return path


def input_file(path):
    path = Path(os.path.abspath(path))
    if path.drive.startswith('\\\\') or any(':' in p for p in path.parts[1:]):
        raise ValueError('需要本地普通文件：' + str(path))
    for part in reversed(path.parents):
        _plain(part)
    if not _plain(path).is_file() or not path.stat().st_size:
        raise ValueError('文件不存在或为空：' + str(path))
    return path


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('发布 JSON 禁止重复键。')
    return result


def _decode(path, data):
    value = json.loads(data.decode('utf-8-sig'), object_pairs_hook=_object)
    if not isinstance(value, dict):
        raise ValueError('需要 JSON 对象：' + str(path))
    return value


def load(path):
    return _decode(path, input_file(path).read_bytes())


def _read_index(folder, pin):
    path = input_file(folder / INDEX)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if pin is not None and digest != pin.lower():
        raise ValueError('Release.json 与指定 SHA-256 不符。')
    return _decode(path, raw), digest


def _version(text):
    if not VERSION.fullmatch(text):
        raise ValueError('发布版本须为 X.Y.Z，每段最多 9 位整数且不带前导零；V11 是 PAK 格式。')
    return tuple(map(int, text.split('.')))


def _base(root, name):
    manifest_path(name)
    for path in (root, root / name):
        if os.path.lexists(path) and not _plain(path).is_dir():
            raise ValueError('不是发布目录：' + str(path))
    return root / name


def _latest(base, before=None):
    if base.exists():
        return max((p.name for p in base.iterdir() if VERSION.fullmatch(p.name)
                    and (before is None or _version(p.name) < _version(before))), key=_version, default=None)


def _unused(folder):
    if os.path.lexists(folder):
        raise ValueError('拒绝覆盖已存在的发布或恢复目录：' + str(folder))


@contextmanager
def _staging(folder):
    _unused(folder)
    folder.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=str(folder.parent)) as temp:
        stage = Path(temp) / 'ready'
        stage.mkdir()
        yield stage
        _unused(folder)
        stage.rename(folder)


def zip_name(name, version):
    return '{}-{}.zip'.format(name, version)


def dependencies(ids, page):
    if (page is not None and (type(page) is not int or page <= 0) or not isinstance(ids, list) or
            any(type(n) is not int or n <= 0 or n == page for n in ids) or len(ids) != len(set(ids))):
        raise ValueError('mod.io ID 必须为正整数，直接依赖不能重复或指向自己。')
    return sorted(ids)


def _image(folder, name):
    if (not isinstance(name, str) or not re.fullmatch(r'[\w-][\w. -]{0,119}\.(?:png|jpe?g)', name, re.I)
            or DEVICE.fullmatch(name.split('.')[0].rstrip())):
        raise ValueError('图片须为 PNG/JPEG，使用安全文件名：' + str(name))
    return folder + '/' + name


def _images(args, stage):
    cover = _image('Cover', args.cover.name) if args.cover else None
    gallery = [_image('Screenshots', path.name) for path in args.screenshot]
    if len({path.casefold() for path in gallery}) != len(gallery):
        raise ValueError('展示图文件名重复。')
    for path, dest in zip([args.cover] + args.screenshot, [cover] + gallery):
        if dest:
            shutil.copyfile(input_file(path), stage / dest)
    if cover or gallery:
        # Use the Windows decoder, never a shell command built from an image name.
        script = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
foreach ($folder in 'Cover','Screenshots') {
  foreach ($file in [IO.Directory]::GetFiles((Join-Path $env:DRG_RELEASE_STAGE $folder))) {
    $stream = [IO.File]::OpenRead($file)
    try {
      $image = [Drawing.Image]::FromStream($stream, $false, $true)
      try {
        $format = if ($file -match '\.png$') { [Drawing.Imaging.ImageFormat]::Png } else { [Drawing.Imaging.ImageFormat]::Jpeg }
        if ($image.RawFormat.Guid -ne $format.Guid) { throw 'Wrong image format' }
      } finally { $image.Dispose() }
    } finally { $stream.Dispose() }
  }
}
"""
        exe = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        result = subprocess.run([str(exe), '-NoProfile', '-NonInteractive', '-Command', script],
                                env=dict(os.environ, DRG_RELEASE_STAGE=str(stage)))
        if result.returncode:
            raise ValueError('Windows 无法解码封面或展示图，或图片内容与扩展名不符。')
    return cover, gallery


def _groups(meta):
    name, version = meta['mod'], meta['version']
    cover, gallery = meta['cover'], meta['screenshots']
    if (cover is not None and (not isinstance(cover, str) or cover != _image('Cover', Path(cover).name)) or
            not isinstance(gallery, list) or any(not isinstance(p, str) or p != _image('Screenshots', Path(p).name)
                                                 for p in gallery) or len({p.casefold() for p in gallery}) != len(gallery)):
        raise ValueError('封面或展示图路径无效。')
    return {'cover': [cover] if cover else [], 'screenshots': gallery, 'notes': NOTES,
            'dependencies': ['Dependencies.json'],
            'files': [name + '.pak', zip_name(name, version), name + '.manifest.json', 'Manifest.json']}


def _inventory(folder, groups):
    files = sorted(p for items in groups.values() for p in items)
    if {p.name for p in folder.iterdir()} - {INDEX} != {'Cover', 'Screenshots', *[p for p in files if '/' not in p]}:
        raise ValueError('发布目录缺失文件或含未登记内容。')
    for sub in ('Cover', 'Screenshots'):
        actual = {sub + '/' + p.name for p in _plain(folder / sub).iterdir()}
        if actual != {n for n in files if n.startswith(sub + '/')}:
            raise ValueError('图片目录与登记不符：' + sub)
    return {p: sha256(input_file(folder / p)) for p in files}


def _verify_zip(path, pak, digest):
    try:
        with ZipFile(path) as archive:
            if archive.namelist() != [pak.name] or archive.getinfo(pak.name).file_size != pak.stat().st_size:
                raise ValueError('玩家 ZIP 必须只含根目录下的同名 PAK。')
            actual = hashlib.sha256()
            with archive.open(pak.name) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    actual.update(block)
            if actual.hexdigest() != digest:
                raise ValueError('玩家 ZIP 内 PAK 内容不符。')
    except (BadZipFile, EOFError, zlib.error) as exc:
        raise ValueError('损坏的发布 ZIP：' + str(path)) from exc


def _live(mod, receipt, meta, deps):
    if (load(mod.receipt) != receipt or sha256(input_file(mod.pak)) != receipt['sha256'] or
            receipt['recipe_sha256'] != recipe_hash(mod) or mod.release != meta['packages'] or
            mod.declarations != deps['declarations'] or mod.overrides != deps['overrides'] or
            mod.imports != deps['imports'] or mod.data.get('patches') != receipt.get('patches')):
        raise ValueError('发布物与当前配方或 dist 不一致，请核实后重新构建。')
    if mod.hub and mod.data['hub']['version'] != meta['version']:
        raise ValueError('Mod Hub 配方版本与发布版本不符，请更新配方后重建。')


def _verify(folder, name, version, pin=None, mod=None):
    _plain(folder)
    index, digest = _read_index(folder, pin)
    meta = load(folder / 'Manifest.json')
    if (meta['mod'] != name or meta['version'] != version or meta['pak_version'] != 'V11' or
            not isinstance(meta['summary'], str) or len(meta['summary']) > 250 or
            meta['summary'] != meta['summary'].strip() or any(ord(c) < 32 for c in meta['summary'])):
        raise ValueError('发布 ID、版本、PAK 格式或摘要无效（摘要单行最多 250 字符）。')
    if _inventory(folder, _groups(meta)) != index:
        raise ValueError('发布物与 Release.json 的 SHA-256 不一致。')
    receipt = load(folder / (name + '.manifest.json'))
    deps = load(folder / 'Dependencies.json')
    pak = folder / (name + '.pak')
    if (receipt['mod'] != name or receipt['version'] != 'V11' or receipt['mount'] != '../../../' or
            receipt['sha256'] != index[pak.name] or receipt['overrides'] != deps['overrides'] or
            receipt['declarations'] != deps['declarations'] or type(deps['confirmed']) is not bool or
            dependencies(deps['modio'], meta['modio_id']) != deps['modio'] or not packages(meta['packages'])):
        raise ValueError('核包记录、依赖或 PAK 不一致。')
    if mod:
        _live(mod, receipt, meta, deps)
    verify_content(SimpleNamespace(release=meta['packages']), pak, receipt['files'])
    _verify_zip(folder / zip_name(name, version), pak, receipt['sha256'])
    return meta, deps, digest


def _diff(base, meta, report, deps):
    previous = _latest(base, meta['version'])
    if not previous:
        return '首个本地版本 / First local release.\n'
    old = base / previous
    _, prior, _ = _verify(old, meta['mod'], previous)
    before = load(old / (meta['mod'] + '.manifest.json'))['files']
    after = report['files']
    changes = ['对照版本 / Compared with ' + previous]
    for label, items in [('新增 / Added', after.keys() - before.keys()),
                         ('移除 / Removed', before.keys() - after.keys()),
                         ('修改 / Changed', {n for n in before.keys() & after.keys() if before[n] != after[n]}),
                         ('新增依赖 / Dependencies added', set(deps['modio']) - set(prior['modio'])),
                         ('移除依赖 / Dependencies removed', set(prior['modio']) - set(deps['modio']))]:
        changes.append('- {}: {}'.format(label, ', '.join(map(str, sorted(items))) or '—'))
    return '\n'.join(changes) + '\n'


def _text(path):
    text = input_file(path).read_text(encoding='utf-8-sig').strip()
    if not text or '\0' in text:
        raise ValueError('说明文件必须是非空 UTF-8 文本。')
    return text + '\n\n'


def _notes(stage, args, meta, deps, diff):
    title = '# {} {}\n\n'.format(meta['mod'], meta['version'])
    ids = ', '.join(map(str, deps['modio'])) if deps['confirmed'] else None
    changes = _text(args.changelog) if args.changelog else ''
    # Keep player-facing facts separate from the internal per-file diff.
    n = len(deps['overrides'])
    changes += ('Direct mod.io dependencies: {}. Overridden assets: {}.\n'
                'mod.io 直接依赖：{}。同路径覆盖：{} 项。\n\n').format(
                    'unconfirmed' if ids is None else ids or 'none', n,
                    '未确认' if ids is None else ids or '无', n)
    (stage / NOTES[2]).write_text(title + changes + diff, encoding='utf-8')
    paths = ', '.join('/Game/' + p for p in deps['overrides'])
    for i, (source, template) in enumerate([
            (args.description_zh, '深岩银河模组。启用 {}。更新前请先停用旧版。\n\nmod.io 依赖：{}\n\n同路径覆盖：{}\n'),
            (args.description_en, 'Deep Rock Galactic mod. Enable {}. Disable older versions first.\n\nmod.io dependencies: {}\n\nOverrides: {}\n')]):
        body = _text(source) if source else (meta['summary'] + '\n\n' if meta['summary'] else '')
        dep_text = ids if ids is not None else ('未确认' if i == 0 else 'Unconfirmed')
        text = title + body + template.format(meta['mod'] + '.pak', dep_text or '—', paths or '—')
        (stage / NOTES[i]).write_text(text, encoding='utf-8')


def _print(folder, digest):
    print('发布目录：{}\nRelease.json SHA-256 {}'.format(folder, digest))


def prepare(args):
    _version(args.version)
    base = _base(RELEASES, args.id)
    folder = base / args.version
    _unused(_base(BACKUPS, args.id) / args.version)
    mod = Mod(args.id)
    ids = dependencies(args.dependency or [], args.modio_id)
    deps = {'modio': ids, 'confirmed': bool(ids or args.no_dependencies), 'declarations': mod.declarations,
            'imports': mod.imports, 'overrides': mod.overrides}
    with _staging(folder) as stage:
        for sub in ('Cover', 'Screenshots'):
            (stage / sub).mkdir()
        cover, gallery = _images(args, stage)
        meta = {'mod': mod.name, 'version': args.version, 'pak_version': 'V11', 'packages': mod.release,
                'modio_id': args.modio_id, 'summary': args.summary or '', 'cover': cover, 'screenshots': gallery}
        for source in (mod.pak, mod.receipt):
            shutil.copyfile(input_file(source), stage / source.name)
        report = load(stage / mod.receipt.name)
        _live(mod, report, meta, deps)
        _notes(stage, args, meta, deps, _diff(base, meta, report, deps))
        for path, data in [('Manifest.json', meta), ('Dependencies.json', deps)]:
            (stage / path).write_text(json_text(data), encoding='utf-8')
        with ZipFile(stage / zip_name(mod.name, args.version), 'x', compression=ZIP_DEFLATED) as archive:
            archive.write(stage / mod.pak.name, mod.pak.name)
        index = _inventory(stage, _groups(meta))
        (stage / INDEX).write_text(json_text(index), encoding='utf-8')
        _, _, digest = _verify(stage, mod.name, args.version)
    _print(folder, digest)
    print('玩家 PAK SHA-256 {}\n仅准备本地文件；正式上传前另跑 release-check --preflight。'.format(report['sha256']))


def checked(args, archived):
    base = _base(BACKUPS if archived else RELEASES, args.id)
    version = args.version if args.version is not None else _latest(base)
    if version is None:
        raise ValueError('找不到本地发布版本：' + str(base))
    _version(version)
    folder = base / version
    mod = None if archived else Mod(args.id)
    meta, deps, digest = _verify(folder, args.id, version, args.sha256, mod)
    _print(folder, digest)
    return folder, meta, deps, digest


def _copy(folder, stage, items, hashes=None):
    for name in items:
        dest = stage / name
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(input_file(folder / name), dest)
        if hashes is not None and sha256(dest) != hashes[name]:
            raise ValueError('恢复副本校验失败：' + name)


def _full(folder, target, meta, pin):
    with _staging(target) as stage:
        for sub in ('Cover', 'Screenshots'):
            (stage / sub).mkdir()
        names = [n for group in _groups(meta).values() for n in group]
        _copy(folder, stage, names + [INDEX])
        _verify(stage, meta['mod'], meta['version'], pin)
    _print(target, pin)


def archive(args):
    folder, meta, _, pin = checked(args, False)
    target = _base(BACKUPS, args.id) / meta['version']
    _full(folder, target, meta, pin)
    print('已备份本地发布物，不包含可编辑工程或远端页面。')


def rollback(args):
    folder, meta, _, pin = checked(args, True)
    groups = _groups(meta)
    label = args.out if args.out is not None else (args.item if args.item in groups or args.item == 'all' else 'selection')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,48}', label) or DEVICE.fullmatch(label):
        raise ValueError('--out 须为 1–48 位英数字、下划线或短横线组成的非设备目录名。')
    base = _base(RESTORES, args.id) / meta['version']
    if os.path.lexists(base):
        _plain(base)
    target = base / label
    if args.item == 'all':
        _full(folder, target, meta, pin)
    else:
        items = groups.get(args.item)
        if any(args.item in values for values in groups.values()):
            items = [args.item]
        if not items:
            raise ValueError('未知或空的恢复项，请使用有效分组或登记的精确相对文件名。')
        with _staging(target) as stage:
            hashes, _ = _read_index(folder, pin)
            _copy(folder, stage, items, hashes)
        print('恢复至 {}：{}'.format(target, ', '.join(items)))
    print('仅恢复本地副本；未改动 dist、游戏或 mod.io。')
