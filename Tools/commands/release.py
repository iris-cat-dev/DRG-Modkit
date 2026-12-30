"""Offline release preparation and comparison with user-exported mod.io metadata."""
from datetime import datetime
import hashlib
from pathlib import Path
import re

from commands.history import emit, local
from core.mod import sha256
from packaging import release


def register(commands):
    prepare = commands.add_parser('release-prepare', help='从已构建成品生成不可覆盖的本地发布目录')
    check = commands.add_parser('release-check', help='复验发布物，可对照 mod.io 公开 JSON，不联网')
    archive = commands.add_parser('release-archive', help='复验并独立备份整版发布物')
    receipt = commands.add_parser('release-receipt', help='离线核验发布后采集的活动文件、扫描和回下载证据')
    receipt.set_defaults(handler=check_receipt)
    receipt.add_argument('id')
    receipt.add_argument('--version', required=True)
    receipt.add_argument('--sha256', required=True, help='发布前另存的归档 Release.json 指纹')
    receipt.add_argument('--observed', type=Path, required=True, help='drg-publish 采集的脱敏 Published.json')
    receipt.add_argument('--modio-id', type=int, help='仅首次发布、归档还没有页面 ID 时补充')
    source = receipt.add_mutually_exclusive_group(required=True)
    source.add_argument('--previous-file-id', type=int, help='发布前从原条目读到的活动文件 ID')
    source.add_argument('--first-file', action='store_true', help='确认本条目此前没有活动文件')
    receipt.add_argument('--out', type=Path, help='另存核验摘要到新 JSON；不复制原始页面和登录信息')
    receipt.add_argument('--expect-tag', action='append', default=[], help='要求发布后仍可见的标签，可重复')
    receipt.add_argument('--download', type=Path, help='可选：独立保存的回下载 ZIP，再逐字节指纹核对')
    receipt.add_argument('--lab', help='可选：复核已结束 Lab 场次与发布 PAK 同源，不代表业务验收')
    rollback = commands.add_parser('release-rollback', help='从备份恢复到新目录，不覆盖工程或远端')
    prepare.set_defaults(handler=release.prepare)
    check.set_defaults(handler=check_release)
    archive.set_defaults(handler=release.archive)
    rollback.set_defaults(handler=release.rollback)
    for parser in (prepare, check, archive, rollback):
        parser.add_argument('id')
        parser.add_argument('--version', required=parser in (prepare, rollback), help='X.Y.Z，检查和归档默认选最高版本')
        if parser is not prepare:
            parser.add_argument('--sha256', help='另存于可信位置的 Release.json 指纹')
    prepare.add_argument('--summary', help='mod.io 页面单行摘要')
    prepare.add_argument('--modio-id', type=int, help='已有 mod.io 页面的数字 ID')
    deps = prepare.add_mutually_exclusive_group()
    deps.add_argument('--dependency', action='append', type=int, help='mod.io 直接依赖的数字 ID，可重复')
    deps.add_argument('--no-dependencies', action='store_true', help='明确确认无外部 mod.io 依赖')
    prepare.add_argument('--changelog', type=Path, help='附在自动差异前的 UTF-8 更新说明')
    prepare.add_argument('--description-zh', type=Path, help='中文介绍正文 UTF-8 文件')
    prepare.add_argument('--description-en', type=Path, help='英文介绍正文 UTF-8 文件')
    prepare.add_argument('--cover', type=Path, help='PNG/JPEG 封面')
    prepare.add_argument('--screenshot', type=Path, action='append', default=[], help='PNG/JPEG 展示图，可按顺序重复')
    check.add_argument('--archived', action='store_true', help='改查独立备份，不依赖当前 dist 和配方')
    check.add_argument('--preflight', action='store_true', help='额外要求已确认依赖、摘要、封面和展示图')
    check.add_argument('--modio', type=Path, help='对照 Get Mod 公开 JSON，同时启用上传前检查')
    check.add_argument('--modio-id', type=int, help='仅用于首次发布时尚未分配 ID 的版本')
    check.add_argument('--modio-dependencies', type=Path, help='完整的 Get Mod Dependencies 公开 JSON')
    check.add_argument('--modio-media', type=Path, help='已另存的原图目录，包含 Cover/ 和 Screenshots/')
    rollback.add_argument('--item', default='all', help='all、cover、screenshots、files、dependencies、notes 或某个精确相对文件名')
    rollback.add_argument('--out', help='ReleaseRestores/<ID>/<版本>/ 下的新目录名，不接受路径')


def _dependency_ids(page, external):
    rows = release.load(external) if external else page.get('dependencies')
    if rows is None and page.get('has_dependencies') is False:
        return []
    if isinstance(rows, dict):
        data = rows.get('data')
        if (not isinstance(data, list) or rows.get('result_offset', 0) != 0 or
                rows.get('result_total', len(data)) != len(data) or rows.get('result_count', len(data)) != len(data)):
            raise ValueError('依赖清单分页不完整，请提供全部直接依赖。')
        rows = data
    if not isinstance(rows, list):
        raise ValueError('页面没有直接依赖明细，请指定 --modio-dependencies。')
    ids = [row.get('mod_id', row.get('id')) if isinstance(row, dict) else row for row in rows]
    if 'has_dependencies' in page and page['has_dependencies'] is not bool(ids):
        raise ValueError('页面 has_dependencies 与导出的依赖明细矛盾。')
    return release.dependencies(ids, page['id'])


def _check_modio(args, folder, meta, deps):
    page = release.load(args.modio)
    expected_id = meta['modio_id'] or args.modio_id
    if expected_id is None or (args.modio_id is not None and args.modio_id != expected_id):
        raise ValueError('需要与准备记录一致的 mod.io 数字 ID；首次发布请补 --modio-id。')
    if type(page.get('id')) is not int or page['id'] <= 0 or page['id'] != expected_id:
        raise ValueError('mod.io 页面 ID 不符。')
    file = page.get('modfile')
    if not isinstance(file, dict) or file.get('version') != meta['version'] or file.get('mod_id', expected_id) != expected_id:
        raise ValueError('mod.io 当前文件的归属或发布版本不符。')
    if page.get('summary') != meta['summary']:
        raise ValueError('mod.io 摘要与本地不符。')
    ids = _dependency_ids(page, args.modio_dependencies)
    if ids != deps['modio']:
        raise ValueError('mod.io 依赖不符：本地 {}，页面 {}'.format(deps['modio'], ids))
    upload = folder / release.zip_name(meta['mod'], meta['version'])
    if 'filesize' in file and file['filesize'] != upload.stat().st_size:
        raise ValueError('mod.io ZIP 文件大小不符。')
    hashes = file.get('filehash', {})
    if not isinstance(hashes, dict):
        raise ValueError('mod.io filehash 无效。')
    if 'md5' in hashes:
        # mod.io exposes the uploaded ZIP's MD5, not the inner PAK's SHA-256.
        digest = hashlib.md5()
        with upload.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
        if digest.hexdigest() != str(hashes['md5']).lower():
            raise ValueError('mod.io ZIP MD5 不符。')
    if 'sha256' in hashes and sha256(upload) != str(hashes['sha256']).lower():
        raise ValueError('mod.io ZIP SHA-256 不符。')
    media = page.get('media')
    images = media.get('images') if isinstance(media, dict) else None
    if not isinstance(images, list) or len(images) != len(meta['screenshots']):
        raise ValueError('mod.io 缺少 media.images 或展示图数量不符。')
    checked = 0
    for item, name in zip([page.get('logo')] + images, [meta['cover']] + meta['screenshots']):
        if not isinstance(item, dict) or item.get('filename') != Path(name).name:
            raise ValueError('mod.io 图片名或顺序不符：' + name)
        if args.modio_media or 'sha256' in item:
            digest = sha256(folder / name)
            if (('sha256' in item and digest != str(item['sha256']).lower()) or
                    (args.modio_media and sha256(release.input_file(args.modio_media / name)) != digest)):
                raise ValueError('mod.io 图片内容不符：' + name)
            checked += 1
    print('仅对照导出 JSON：页面 {}，版本、摘要、依赖、图片名称与顺序相符。图片字节已核 {}/{}；ZIP 哈希{}。'.format(
        expected_id, checked, len(images) + 1, '已核对' if {'md5', 'sha256'} & hashes.keys() else '未提供'))


def _preflight(meta, deps):
    if not meta['cover'] or not meta['screenshots'] or not meta['summary'] or not deps['confirmed']:
        raise ValueError('上传前须明确摘要、封面、展示图及依赖（无依赖也要显式 --no-dependencies）。')


def check_receipt(args):
    folder, meta, deps, pin = release.checked(args, True)
    _preflight(meta, deps)
    data = release.load(args.observed)
    # Never store, follow or print a signed link, request headers or browser session data.
    expected = meta['modio_id'] or args.modio_id
    page = data.get('mod_id')
    if (data.get('game_id') != 2475 or type(page) is not int or page <= 0 or page != expected or
            (args.modio_id is not None and args.modio_id != page) or
            not re.fullmatch(r'https://mod\.io/g/drg/m/[a-zA-Z0-9_-]+', str(data.get('url', '')))):
        raise ValueError('需要正确的 DRG 页面 ID 和无参数的 mod.io 条目地址。')
    active, previous = data.get('active_file_id'), data.get('previous_file_id')
    if (type(active) is not int or active <= 0 or data.get('file_live') is not True or
            'previous_file_id' not in data or previous != args.previous_file_id or
            (previous is not None and (type(previous) is not int or previous <= 0 or previous == active)) or
            data.get('version') != meta['version']):
        raise ValueError('未确认新文件已成为指定版本的活动文件；请复查原条目，不要重复上传。')
    when = data.get('observed_at')
    if not isinstance(when, str) or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z', when):
        raise ValueError('observed_at 需要 UTC 取证时间。')
    datetime.strptime(when, '%Y-%m-%dT%H:%M:%S.%fZ' if '.' in when else '%Y-%m-%dT%H:%M:%SZ')
    tags = data.get('public_tags')
    if not isinstance(tags, list) or not all(isinstance(tag, str) and tag.strip() for tag in tags):
        raise ValueError('需要公开页实见的 public_tags 列表。')
    if not set(args.expect_tag).issubset(tags):
        raise ValueError('发布后缺少预期标签：' + ', '.join(sorted(set(args.expect_tag) - set(tags))))
    if data.get('scan') != 'No virus detected' or data.get('public_release_notes_match') is not True:
        raise ValueError('尚未确认文件扫描通过或公开更新说明一致。')
    archive = folder / release.zip_name(args.id, args.version)
    download = data.get('download')
    if (not isinstance(download, dict) or download.get('status') != 200 or
            download.get('size') != archive.stat().st_size or download.get('sha256') != sha256(archive)):
        raise ValueError('活动文件的完整下载状态、ZIP 大小或 SHA-256 与归档不符。')
    if args.download:
        received = release.input_file(args.download)
        if release.BACKUPS in received.parents or release.RELEASES in received.parents or received.stat().st_nlink != 1:
            raise ValueError('请使用从活动文件独立下载的 ZIP，不用发布目录、归档或硬链接代替。')
        if sha256(received) != download['sha256']:
            raise ValueError('独立回下载 ZIP 与记录不符。')
    pak_hash = sha256(folder / (args.id + '.pak'))
    if args.lab:
        from commands.lab import verified_report
        run = verified_report(args.id, args.lab)
        if (not run['launched'] or run['exit_code'] != 0 or not run['exited_at'] or
                run['pak_sha256'] != pak_hash):
            raise ValueError('指定 Lab 未正常运行结束，或试用 PAK 与发布归档不同。')
        print('Lab 的 PAK 与归档相符；仅核对文件身份，不判定实测通过。')
    if args.out:
        output = local(args.out, '.json', output=True)
        if release.BACKUPS in output.parents or release.RELEASES in output.parents:
            raise ValueError('回执摘要应单独存放，不得改写发布和备份目录。')
        result = {'mod_id': page, 'version': args.version, 'previous_file_id': previous, 'active_file_id': active,
                  'observed_at': when, 'release_sha256': pin, 'pak_sha256': pak_hash,
                  'zip_sha256': download['sha256'], 'download_rehashed': bool(args.download),
                  'lab': args.lab, 'matched_tags': args.expect_tag}
        emit(output, result, 0)
    print('独立 ZIP 已重算指纹。' if args.download else '按采集的下载指纹对照，未重新读取远端 ZIP 文件。')
    print('页面 {}，文件 {} → {}，取证时间 {}，ZIP SHA-256 {}'.format(
        page, previous, active, when, download['sha256']))
    print('仅核验已采集的发布回执和本地归档，未联网，不代表当前页面状态或官方审核结论。')


def check_release(args):
    if not args.modio and (args.modio_dependencies or args.modio_media or args.modio_id is not None):
        raise ValueError('mod.io 对照选项须配合 --modio。')
    folder, meta, deps, _ = release.checked(args, args.archived)
    if args.preflight or args.modio:
        _preflight(meta, deps)
        print('本地上传前材料检查通过。')
    if args.modio:
        _check_modio(args, folder, meta, deps)
    print('仅完成本地核对，未联网、未上传，不能据此认定已发布。')
