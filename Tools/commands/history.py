"""Offline mod.io file history and local PAK comparisons. No network or account access."""
from datetime import datetime, timedelta
from pathlib import Path
import re

from analysis.diff import Snapshot, compare, scope
from core.engine import read_json
from core.mod import json_text


def register(commands):
    diff = commands.add_parser('pak-diff', help='按实际条目 SHA-256 对照两份本地 PAK')
    diff.add_argument('old', type=Path)
    diff.add_argument('new', type=Path)
    diff.set_defaults(handler=pak_diff)
    history = commands.add_parser('mod-history', help='离线定位 mod.io 历史版本，对照已获授权的本地 PAK')
    history.add_argument('metadata', nargs='?', type=Path, help='mod.io Get Modfiles 的本地 JSON 页')
    history.add_argument('--page', type=Path, action='append', default=[], help='追加同一 Mod 的其他 JSON 页')
    locate = history.add_mutually_exclusive_group()
    locate.add_argument('--file-id', type=int, help='精确定位 modfile ID')
    locate.add_argument('--version', help='精确版本，重名时保留所有结果')
    locate.add_argument('--search', help='在变更日志、版本号及文件名中搜索')
    history.add_argument('--pak', action='append', default=[], metavar='ID=PATH',
                         help='指定本地包，可重复。无元数据时用 版本标签=路径，按传入顺序比较')
    history.set_defaults(handler=mod_history)
    for parser in (diff, history):
        parser.add_argument('--details', action='store_true', help='解码有变化的包，对照依赖、CDO、函数、控件')
        parser.add_argument('--allow', action='append', default=[], metavar='PATH',
                            help='允许变化的完整包名或精确条目，可重复；越界仍给报告且退出 1')
        parser.add_argument('--out', type=Path, help='新建 JSON 文件，默认打印到终端')


def local(path, suffix, output=False):
    if (path.suffix.lower() != suffix or path.drive.startswith('\\\\')
            or any(':' in part or Path(part).is_reserved() or part.endswith((' ', '.'))
                   for part in path.parts if part != path.anchor and part != '..')):
        raise ValueError('需要本地 {} 文件：{}'.format(suffix, path))
    if output:
        if '..' in path.parts or path.is_symlink() or path.exists():
            raise ValueError('输出不能越级或覆盖已有路径：' + str(path))
        parent = path.parent.resolve(strict=True)
        if parent.drive.startswith('\\\\'):
            raise ValueError('请使用本地输出目录。')
        return parent / path.name
    real = path.resolve(strict=True)
    if real.suffix.lower() != suffix or not real.is_file() or real.drive.startswith('\\\\'):
        raise ValueError('不是本地 {} 文件：{}'.format(suffix, path))
    return real


def emit(out, report, unexpected):
    text = json_text(report)
    if out is None:
        print(text, end='')
    else:
        path = local(out, '.json', output=True)
        with path.open('x', encoding='utf-8') as stream:
            try:
                stream.write(text)
                stream.flush()
            except BaseException:
                stream.close()
                path.unlink()
                raise
        print(out)
    if unexpected:
        raise ValueError('发现 {} 项预期范围以外的变化，见报告 unexpected。'.format(unexpected))


def pak_diff(args):
    allowed = scope(args.allow)
    old, new = local(args.old, '.pak'), local(args.new, '.pak')
    first = Snapshot(old)
    report = compare(first, first if old == new else Snapshot(new), args.details, allowed)
    emit(args.out, report, len(report['unexpected']))


def integer(value, key, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError('mod.io 元数据数值无效：' + key)
    return value


def modfile(row):
    if not isinstance(row, dict):
        raise ValueError('mod.io 文件记录必须是对象。')
    # Only retain public provenance fields, never download URLs or arbitrary blobs.
    item = {k: integer(row.get(k), k, 1) for k in ('id', 'mod_id', 'date_added')}
    if item['date_added'] > 253402300799:
        raise ValueError('date_added 需要 Unix 秒。')
    item['utc'] = (datetime(1970, 1, 1) + timedelta(seconds=item['date_added'])).isoformat() + 'Z'
    for key in ('version', 'filename', 'changelog'):
        value = row.get(key)
        if value is not None and not isinstance(value, str):
            raise ValueError('mod.io 元数据字段应为字符串：' + key)
        item[key] = value or ''
    if 'filesize' in row:
        item['filesize'] = integer(row['filesize'], 'filesize')
    if row.get('filehash') is not None:
        md5 = row['filehash'].get('md5') if isinstance(row['filehash'], dict) else None
        if not isinstance(md5, str) or not re.fullmatch('[a-fA-F0-9]{32}', md5):
            raise ValueError('mod.io filehash.md5 无效。')
        item['archiveMd5'] = md5
    return item


def timeline(paths):
    records, totals, positions = {}, set(), set()
    for path in paths:
        page = read_json(local(path, '.json'))
        rows = page.get('data') if isinstance(page, dict) else page
        if not isinstance(rows, list) or not rows:
            raise ValueError('需要非空的 mod.io Get Modfiles 数据页或文件数组。')
        if isinstance(page, dict):
            count = integer(page.get('result_count', len(rows)), 'result_count')
            if count != len(rows) or count > integer(page.get('result_limit', count), 'result_limit'):
                raise ValueError('mod.io 分页数量不符。')
            offset = integer(page.get('result_offset', 0), 'result_offset')
            if 'result_total' in page:
                total = integer(page['result_total'], 'result_total')
                if offset + count > total:
                    raise ValueError('mod.io 分页超出总数。')
                totals.add(total)
            if 'result_offset' in page:
                indexes = range(offset, offset + count)
                if not positions.isdisjoint(indexes):
                    raise ValueError('mod.io 数据页重叠。')
                positions.update(indexes)
        for row in rows:
            item = modfile(row)
            if item['id'] in records:
                raise ValueError('重复的 modfile ID：{}'.format(item['id']))
            records[item['id']] = item
    if len({item['mod_id'] for item in records.values()}) != 1:
        raise ValueError('不能混用不同 Mod 的版本记录。')
    total = next(iter(totals), None)
    if len(totals) > 1 or total is not None and total < len(records):
        raise ValueError('mod.io 分页总数不一致，请使用同一查询的快照。')
    return sorted(records.values(), key=lambda item: (item['date_added'], item['id'])), total


def locate(args, items):
    if any(text is not None and not text.strip() for text in (args.search, args.version)):
        raise ValueError('版本或关键词不能为空。')
    matches = []
    for item in items:
        if args.file_id is not None and item['id'] != args.file_id:
            continue
        if args.version is not None and item['version'] != args.version:
            continue
        if args.search and not any(args.search.casefold() in item[key].casefold()
                                   for key in ('version', 'filename', 'changelog')):
            continue
        matches.append(item['id'])
    if not matches:
        raise ValueError('在所给元数据中找不到匹配版本。')
    return matches


def mod_history(args):
    allowed = scope(args.allow)
    if (args.details or allowed) and len(args.pak) < 2:
        raise ValueError('差异选项至少需要两份本地 --pak。')
    report = {'comparisons': []}
    if args.metadata:
        items, total = timeline([args.metadata] + args.page)
        report.update(modId=items[0]['mod_id'], resultTotal=total, timeline=items, matches=locate(args, items))
        order = [item['id'] for item in items]
    else:
        if args.page or any(v is not None for v in (args.search, args.file_id, args.version)) or len(args.pak) < 2:
            raise ValueError('请提供 mod.io JSON，或按时间顺序传入至少两次 --pak 标签=路径。')
        order = []
    paths = {}
    for pair in args.pak:
        label, sep, filename = pair.partition('=')
        if not sep or not filename or not label.strip():
            raise ValueError('--pak 应为 modfile ID=本地路径，无元数据时为 标签=本地路径。')
        if args.metadata:
            if not re.fullmatch('[1-9][0-9]*', label) or int(label) not in order:
                raise ValueError('--pak 必须绑定已导入的 modfile ID。')
            label = int(label)
        else:
            order.append(label)
        if label in paths:
            raise ValueError('重复绑定同一版本：{}'.format(label))
        paths[label] = local(Path(filename), '.pak')
    previous = None
    report['localPaks'] = []
    for index, key in enumerate(order):
        if key not in paths:
            continue
        current = Snapshot(paths[key])
        report['localPaks'].append({'key': key, **current.source})
        if previous is not None:
            diff = compare(previous, current, args.details, allowed)
            report['comparisons'].append({'from': order[start], 'to': key, 'skipped': order[start + 1:index], 'diff': diff})
        previous, start = current, index
    emit(args.out, report, sum(len(pair['diff']['unexpected']) for pair in report['comparisons']))
