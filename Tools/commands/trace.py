"""One native SaveGame per entry lifetime; no cross-slot timestamp inference."""
import math
from pathlib import Path
import re

from analysis.events import TRACE_LIMIT, read_trace


_FIELDS = ('name', 'target', 'member', 'event')


def register(commands):
    new = commands.add_parser('new-trace', help='创建多路委托采集器，共用场次、世界时间与全局序号')
    new.add_argument('id')
    new.add_argument('--entry', choices=('InitCave', 'InitSpacerig'), help='默认使用导入 watch 的入口，否则 InitCave')
    new.add_argument('--source', nargs=4, action='append', default=[], metavar=('NAME', 'TARGET', 'MEMBER', 'EVENT'),
                     help='添加来源，可重复；合计 2–8 路')
    new.add_argument('--watch', action='append', default=[], metavar='ID', help='复制现有带事件的 watch 配方，以 ID 命名')
    new.set_defaults(handler=_new)
    for task, help_text in (('trace-read', '解码单场多路采集存档，输出全局时间线'),
                            ('trace-report', '检查事件间隔、漏触发、疑似重复及前后配对'),
                            ('trace-compare', '比较两次独立采集的计数、间隔与配对差异')):
        cmd = commands.add_parser(task, help=help_text)
        cmd.add_argument('id')
        cmd.add_argument('slot', type=Path, help='SG_Trace 的 .sav 文件')
        cmd.add_argument('--session', help='要求指定场次 GUID；比较时检查第一场')
        cmd.add_argument('--out', type=Path, help='只写新的 JSON，省略时打印')
        if task == 'trace-compare':
            cmd.add_argument('other', type=Path, help='同配方、同端别的另一场 .sav 文件')
            cmd.add_argument('--other-session', help='要求第二场 GUID')
        if task != 'trace-read':
            cmd.add_argument('--expect', nargs=2, action='append', default=[], metavar=('NAME', 'COUNT'),
                             help='按来源核对整场触发次数，可重复')
            cmd.add_argument('--pair', nargs=2, action='append', default=[], metavar=('START', 'END'),
                             help='按先后配对两路事件，计算延迟与缺口，可重复')
            cmd.add_argument('--duplicate-window', type=float, default=0.0, metavar='SECONDS',
                             help='连续同源同内容事件的可疑间隔上限，默认只标记同一世界时刻')
        cmd.set_defaults(handler=_analyze)


def layout(data):
    from core.mod import check_entry, check_probe
    check_entry(data)
    sources = data.get('sources')
    if not isinstance(sources, list) or not 2 <= len(sources) <= TRACE_LIMIT:
        raise ValueError('trace 需要 2–8 路来源；单路请使用 new-watch --capture。')
    names, listeners = set(), set()
    for source in sources:
        if not isinstance(source, dict) or source.keys() != set(_FIELDS):
            raise ValueError('每路必须且只能包含 name、target、member、event。')
        check_probe(dict(source, entry=data['entry'], generator='watch', capture=True))
        name = source['name']
        if not isinstance(name, str) or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,39}', name) or name.lower() in names:
            raise ValueError('来源别名须唯一，字母开头，仅英文、数字、下划线，最长 40 位。')
        if any(not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,1022}', field) for field in
               (source['target'].split('.')[1], source['event'], source['member'])):
            raise ValueError('无效的观测类名、事件或成员：' + name)
        listener = (source['target'].lower(), source['event'].lower())
        if listener in listeners:
            raise ValueError('同一类上的同一事件不能重复订阅：' + name)
        names.add(name.lower())
        listeners.add(listener)
    return {'generator', 'entry', 'sources'}, [data['entry'], 'SG_Trace'], [], {data['entry']: ['SG_Trace']}


def _watch(name):
    from core.engine import LIGHT, ROOT, SDK
    from core.mod import EXAMPLE_MODS, Mod, check_id
    if not LIGHT or name == ROOT.name:
        return Mod(name)
    # --watch explicitly imports a recipe; never change the target for writes.
    from commands.transfer import marker, recipe_path
    from core.context import plain
    from packaging.handoff import safe_file
    check_id(name)
    sibling = plain(ROOT.parent / name)
    if (sibling / 'Project.json').is_file():
        path = safe_file(recipe_path(sibling, marker(sibling, name)), sibling)
    else:
        path = safe_file(SDK / EXAMPLE_MODS / (name + '.json'), SDK)
    return Mod(name, path=path)


def _new(args):
    from core.mod import write_recipe
    sources = [dict(zip(_FIELDS, fields)) for fields in args.source]
    entry = args.entry
    for name in args.watch:
        mod = _watch(name)
        if mod.generator != 'watch' or 'event' not in mod.data:
            raise ValueError('--watch 需要带 event 的 watch 清单：' + name)
        if entry and entry != mod.data['entry']:
            raise ValueError('不能把不同入口的 watch 合并为一场。')
        entry = mod.data['entry']
        sources.append(dict(name=name, **{key: mod.data[key] for key in _FIELDS[1:]}))
    recipe = {'generator': 'trace', 'entry': entry or 'InitCave', 'sources': sources}
    layout(recipe)
    write_recipe(args.id, recipe)


def _stats(seconds):
    if not seconds:
        return None
    return {'min': min(seconds), 'max': max(seconds), 'mean': sum(seconds) / len(seconds)}


def _pair(events, start, end):
    pending, matches, missing_start, missing_end = None, [], [], []
    for event in events:
        if event['source'] == start:
            if pending is not None:
                missing_end.append(pending['seq'])
            pending = event
        elif event['source'] == end:
            if pending is None:
                missing_start.append(event['seq'])
            else:
                matches.append({'start_seq': pending['seq'], 'end_seq': event['seq'],
                                'seconds': event['time'] - pending['time']})
                pending = None
    if pending is not None:
        missing_end.append(pending['seq'])
    return {'start': start, 'end': end, 'matches': matches, 'missing_start': missing_start, 'missing_end': missing_end,
            'latency_seconds': _stats([match['seconds'] for match in matches])}


def _report(trace, args):
    window = args.duplicate_window
    if not math.isfinite(window) or window < 0:
        raise ValueError('重复间隔必须是非负有限秒数。')
    by_name = {source['name']: [] for source in trace['sources']}
    for event in trace['events']:
        by_name[event['source']].append(event)
    expected = {}
    for name, count in args.expect:
        if name not in by_name or name in expected or not re.fullmatch('[0-9]{1,10}', count) or int(count) > 2147483647:
            raise ValueError('期望次数须为非负 int32，且来源已声明且不重复：' + name)
        expected[name] = int(count)
    report = {key: value for key, value in trace.items() if key not in ('sources', 'events')}
    report.update(duplicate_window=window, sources={}, pairs=[])
    for source in trace['sources']:
        name, total = source['name'], source['total']
        rows = by_name[name]
        intervals, possible = [], []
        for previous, row in zip(rows, rows[1:]):
            gap = row['time'] - previous['time']
            intervals.append(gap)
            if gap <= window and all(row[key] == previous[key] for key in ('target', 'value', 'params')):
                possible.append(row['seq'])
        summary = dict(source, retained=len(rows), overwritten=total - len(rows), intervals_seconds=intervals,
                       interval_stats=_stats(intervals), possible_duplicates=possible)
        if name in expected:
            delta = total - expected[name]
            summary.update(expected=expected[name], missing=max(0, -delta), excess=max(0, delta))
        report['sources'][name] = summary
    report['silent_sources'] = [name for name, rows in by_name.items() if not rows]
    for start, end in args.pair:
        if start == end or start not in by_name or end not in by_name:
            raise ValueError('配对需要两个不同的已声明来源。')
        # Only pair positions for which both rings still have complete coverage.
        after = max((by_name[n][0]['seq'] for n in (start, end) if report['sources'][n]['overwritten']), default=1)
        pair = _pair((e for e in trace['events'] if e['seq'] >= after), start, end)
        pair['from_seq'] = after
        report['pairs'].append(pair)
    return report


def _difference(left, right):
    return right['mean'] - left['mean'] if left and right else None


def _compare(first, second, args):
    if first['session'] == second['session']:
        raise ValueError('比较需要两个不同场次，不能使用同场的两次快照。')
    if any(first[k] != second[k] for k in ('entry', 'origin', 'side')):
        raise ValueError('比较要求入口、采集环境及端别一致。')
    def schema(trace):
        return {s['name']: (s['target'], s['member'], s['event'], s['signature']) for s in trace['sources']}
    if schema(first) != schema(second):
        raise ValueError('比较要求来源、事件、成员和参数签名一致。')
    a, b = _report(first, args), _report(second, args)
    sources = {}
    for name, left in a['sources'].items():
        right = b['sources'][name]
        sources[name] = {'total': right['total'] - left['total'],
                         'possible_duplicates': len(right['possible_duplicates']) - len(left['possible_duplicates']),
                         'mean_interval_seconds': _difference(left['interval_stats'], right['interval_stats'])}
    pairs = [{'start': left['start'], 'end': left['end'], 'matches': len(right['matches']) - len(left['matches']),
              'missing_start': len(right['missing_start']) - len(left['missing_start']),
              'missing_end': len(right['missing_end']) - len(left['missing_end']),
              'mean_latency_seconds': _difference(left['latency_seconds'], right['latency_seconds'])}
             for left, right in zip(a['pairs'], b['pairs'])]
    return {'first': a, 'second': b, 'second_minus_first': {'sources': sources, 'pairs': pairs}}


def _analyze(args):
    from core.mod import json_text

    def load(slot, session):
        trace = read_trace(slot, args.id)
        if session is not None and session.upper() != trace['session']:
            raise ValueError('存档不是指定场次：' + str(slot))
        return trace

    result = load(args.slot, args.session)
    if args.task == 'trace-report':
        result = _report(result, args)
    elif args.task == 'trace-compare':
        result = _compare(result, load(args.other, args.other_session), args)
    if args.out is None:
        print(json_text(result), end='')
    else:
        with args.out.open('x', encoding='utf-8') as stream:
            stream.write(json_text(result))
        print('已写入：', args.out)
