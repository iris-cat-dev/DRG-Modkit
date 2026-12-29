"""Business acceptance from reproducible SDK, package and isolated game evidence."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import subprocess

from analysis.events import read_events
from commands import verification
from core.engine import CONTENT, ROOT, check_modules, engine_dir, exclusive, read_json
from core.mod import GENERATORS, Mod, json_text, sha256
from packaging.pack import verify


LEVELS = {'L1': '静态资产', 'L2': 'SDK 蓝图执行（非零售）', 'L3': '成品核包',
          'L4': '零售单机', 'L5': '同进程退场重进', 'L6': '零售双端与迟加入'}
ROLES = ('solo', 'host', 'client')
SDK_GENERATORS = ('starter', 'watch', 'trace', 'hud', 'locale', 'report', 'presentation')


def register(commands):
    plan = commands.add_parser('acceptance-plan', help='新建业务验收计划，不覆盖已有计划')
    plan.add_argument('id')
    for field in ('scenario', 'metric', 'event'):
        plan.add_argument('--' + field, required=True)
    plan.add_argument('--minimum', type=float, help='每条读数允许的下界（含）')
    plan.add_argument('--maximum', type=float, help='每条读数允许的上界（含）')
    plan.add_argument('--min-change', type=float, default=0, help='首末最小变化量；即使填 0 也必须变化')
    plan.add_argument('--direction', choices=('up', 'down', 'any'), default='any')
    plan.add_argument('--triggers', type=int, default=1, help='最少实际触发次数')
    plan.add_argument('--game-version', help='限定 Lab 记录的游戏版本')
    plan.add_argument('--max-age-hours', type=int, default=24, help='SDK / 实机证据有效期')
    plan.add_argument('--require', nargs='+', choices=LEVELS, default=['L4', 'L5'], help='必过层，默认 L4 L5')
    plan.set_defaults(handler=create_plan)
    manual = commands.add_parser('acceptance-verify', help='显式授权并运行 manual 的 SDK 验证器，不生成资产')
    manual.add_argument('id')
    manual.add_argument('--commandlet', required=True, help='已审阅、明确启用验证的业务 Commandlet 短名')
    manual.set_defaults(handler=verify_manual)
    collect = commands.add_parser('acceptance-collect', help='采集当前 SDK / PAK 与指定 Lab 证据，立即判定')
    collect.add_argument('id')
    collect.add_argument('--sdk', action='store_true', help='先在 UE 重载执行 ' + '/'.join(SDK_GENERATORS) + ' 验证器')
    for role in ROLES:
        collect.add_argument('--' + role, metavar='LAB_RUN', help='本工程 lab-report 场次目录名')
    collect.set_defaults(handler=collect_evidence)
    report = commands.add_parser('acceptance-report', help='重新读取原始证据并复判，拒绝过期与变更')
    report.add_argument('id')
    report.add_argument('collection', help='acceptance-collect 输出的采集编号')
    report.set_defaults(handler=report_evidence)


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _text(value):
    return isinstance(value, str) and value.strip() and '\0' not in value


def _number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _plan_path(mod):
    return ROOT / 'Tests' / mod.name / 'acceptance.json'


def _validate(plan):
    fields = {'scenario', 'metric', 'event', 'minimum', 'maximum', 'min_change', 'direction',
              'triggers', 'game_version', 'max_age_hours', 'require'}
    _require(isinstance(plan, dict) and plan.keys() == fields, '验收计划字段不全或含未知字段')
    for field in ('scenario', 'metric', 'event'):
        _require(_text(plan[field]), field + ' 必须非空')
    _require(plan['game_version'] is None or _text(plan['game_version']), '游戏版本不能为空')
    _require(plan['direction'] in ('up', 'down', 'any'), '无效变化方向')
    for field in ('triggers', 'max_age_hours'):
        _require(type(plan[field]) is int and plan[field] > 0, field + ' 必须是正整数')
    lo, hi = plan['minimum'], plan['maximum']
    _require(all(x is None or _number(x) for x in (lo, hi)) and (lo is None or hi is None or lo < hi), '读数范围无效')
    _require(_number(plan['min_change']) and plan['min_change'] >= 0, '最小变化量无效')
    required = plan['require']
    _require(isinstance(required, list) and required and all(isinstance(x, str) and x in LEVELS for x in required)
             and len(set(required)) == len(required), '必过层不能为空、重复或超出 L1–L6')


def create_plan(args):
    path = _plan_path(Mod(args.id))
    plan = {k: v for k, v in vars(args).items() if k not in ('task', 'handler', 'id')}
    _validate(plan)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        stream.write(json_text(plan))
    print(path)


def verify_manual(args):
    mod = Mod(args.id)
    path = _plan_path(mod)
    _validate(read_json(path))
    verification.execute(mod, path, args.commandlet)


def _utc(value):
    _require(_text(value), '缺少 UTC 时间')
    stamp = datetime.fromisoformat(value[:-1] + '+00:00' if value.endswith('Z') else value)
    _require(stamp.tzinfo is not None, '时间必须含时区：' + value)
    return stamp.timestamp()


def _measure(plan, readings, events):
    _require(len(readings) >= 2, '缺少至少两个业务读数：' + plan['metric'])
    values = [row['value'] for row in readings]
    _require(all(map(_number, values)), '业务读数必须为有限数值，不能用布尔值或文本代替')
    _require(readings[0]['time'] < readings[-1]['time'], '首末读数时间没有前进')
    lo, hi = plan['minimum'], plan['maximum']
    _require((lo is None or min(values) >= lo) and (hi is None or max(values) <= hi), '业务读数超出计划范围')
    delta = values[-1] - values[0]
    _require(_number(delta) and delta != 0 and abs(delta) >= plan['min_change'], '业务读数固定或变化不足：{}'.format(delta))
    _require(plan['direction'] in ('any', 'up' if delta > 0 else 'down'), '变化方向不符：{}'.format(delta))
    _require(len(events) >= plan['triggers'], '实际触发次数不足：{} × {}'.format(plan['event'], len(events)))
    seq = [e['seq'] for e in events]
    _require(all(type(i) is int and i > 0 for i in seq) and seq == sorted(set(seq)), '业务事件序号重复、乱序或无效')
    return {'first': values[0], 'last': values[-1], 'delta': delta, 'triggers': len(events)}


def _slot(mod, plan, slot, retail):
    cfg = mod.data
    identity = {}
    if mod.generator == 'trace':
        from analysis.events import read_trace
        data = read_trace(slot, mod.name)
        _require(data['side'] == 'Standalone' and data['entry'] == cfg['entry']
                 and data['origin'] == ('Game' if retail else 'SDK'), 'trace 端别、入口或来源不符')
        matches = [s for s in cfg['sources'] if s['event'] == plan['event']]
        _require(len(matches) == 1, '计划事件必须唯一定位一个 trace 来源')
        source = matches[0]
        rows = [r for r in data['events'] if r['source'] == source['name']]
        identity = {'round': data['session'], 'alias': source['name'], 'total': data['total']}
    else:
        source = cfg
        rows = read_events(slot, mod.name)
    _require(rows, '事件槽没有计划所需的样本')
    row = rows[0]
    _require(row['side'] == 'Standalone' and row['target_class'] == source['target']
             and row['member'] == source['member'] and row['event'] == source['event'] == plan['event'],
             '逐事件槽目标、成员、事件或端别不符')
    if retail:
        scenario = {'InitCave': 'Mission', 'InitSpacerig': 'SpaceRig'}[cfg['entry']]
        _require(plan['scenario'] == scenario, '入口不匹配目标场景')
        # WatchCheck::Trigger sets world time to the exact synthetic broadcast index.
        if mod.generator == 'watch':
            _require(not all(r['time'] == r['seq'] for r in rows), '与 SDK 人工驱动的时间序列无法区分')
        _require(len({r['target'] for r in rows}) == 1, '不能把不同目标的读数拼成一次变化')
    metric = plan['metric']
    _require(metric == row['member'] or metric.startswith('params.'), 'metric 应为观测成员或 params.参数名')
    _require(all(a['time'] <= b['time'] for a, b in zip(rows, rows[1:])), '事件时间倒退')
    readings = [{'time': r['time'], 'target': r['target'],
                 'value': r['value'] if metric == row['member'] else r['params'][metric[7:]]} for r in rows]
    return {**identity, 'readings': readings, 'events': [{'seq': r['seq'], 'time': r['time']} for r in rows]}


def _sdk(mod, plan, pin, since, detail):
    if mod.generator == 'manual':
        return verification.assess(mod, _plan_path(mod), pin, since, detail)
    _require(mod.generator in SDK_GENERATORS, '仅接收带运行断言的验证日志：' + '/'.join(SDK_GENERATORS))
    log = mod.work / 'Verify.log'
    stamp = pin(log)
    _require(stamp >= since, 'SDK 日志早于计划、资产或已过期，使用 --sdk')
    text = log.read_text(encoding='utf-8-sig', errors='replace')
    subject = mod.name
    if mod.generator == 'locale':
        subject += ': {} rows, {} cultures'.format(len(mod.data['rows']), len(mod.data['cultures']))
    elif mod.generator not in ('hud', 'report', 'presentation'):
        subject = '/Game/' + mod.name + '/' + mod.data['entry']
    marker = GENERATORS[mod.generator][2] + ' ' + subject
    _require(re.search(re.escape(marker) + r'(?=\s|$)', text) and ': Error:' not in text,
             '缺少本 Mod 的 SDK 运行成功标记或日志含错误')
    detail.update(source=str(log.relative_to(ROOT)), marker=marker, synthetic=True)
    if mod.generator == 'presentation':
        _require('equipment' in mod.data or 'animation' in mod.data, '纯资源配方没有运行时蓝图，不能判定 L2')
        _require('DRG_PRESENTATION_RUNTIME_OK:' in text, '缺少装备或动作运行断言')
        return
    if mod.generator in ('hud', 'locale', 'report'):
        return  # The commandlet exercises the widgets; there is no business event stream.
    if mod.generator == 'starter':
        _require('DRG_WAIT_OK ' in text or 'DRG_HUB_OK ' in text, '缺少入口蓝图执行记录')
        return
    if mod.generator == 'watch':
        _require('Watch SDK: ' in text, '缺少观测蓝图执行记录')
        if not mod.data.get('capture'):
            return
    slot = mod.work / ('Trace.sav' if mod.generator == 'trace' else 'WatchEvents.sav')
    _require(since <= pin(slot) <= stamp, 'SDK 事件槽过期或晚于验证日志')
    detail.update(_slot(mod, plan, slot, False))
    count = detail.get('total', len(detail['events']))
    marker = 'DRG_{}_CAPTURE_OK broadcasts={} '.format(mod.generator.upper(), count)
    _require(marker in text, 'SDK 日志与事件槽不匹配')
    detail.update(_measure(plan, detail['readings'], detail['events']))


def _log_rows(path, mod, plan, run, modified):
    with path.open(encoding='utf-8-sig', errors='replace') as stream:
        for line in stream:
            prefix, marker, payload = line.partition('DRG_ACCEPT ')
            if not marker or (prefix and not prefix.endswith(' ')):
                continue
            row = json.loads(payload)
            _require(isinstance(row, dict), '非法 DRG_ACCEPT 记录')
            if row.get('mod') != mod.name or row.get('scenario') != plan['scenario']:
                continue
            _require(row.get('role') == run['role'] and row.get('origin') == 'game', '端别不符或不是实机业务记录')
            _require(isinstance(row.get('round'), str) and re.fullmatch('[0-9a-fA-F]{32}', row['round'])
                     and int(row['round'], 16), '业务记录缺少非零场次 GUID')
            row['time'] = _utc(row['at'])
            _require(_utc(run['started_at']) <= row['time'] <= min(modified, _utc(run['exited_at'])), '业务记录不在本进程时间窗内')
            yield row


def _rounds(rows, plan):
    """Partition a single process log. Never merge samples from different worlds."""
    rounds = []
    last = None
    for row in rows:
        stamp = row['time']
        _require(last is None or last <= stamp, '业务日志时间倒退')
        last = stamp
        kind = row['kind']
        if kind == 'enter':
            _require(not any(r['round'] == row['round'] for r in rounds), '重复进场或复用旧场次')
            rounds.append({'round': row['round'], 'enter': stamp, 'readings': [], 'events': []})
            continue
        _require(rounds and rounds[-1]['round'] == row['round'], '未进场或混用不同场次')
        current = rounds[-1]
        if kind in ('leave', 'return'):
            _require(kind not in current and (kind == 'leave' or 'leave' in current), '退场或回站顺序错误')
            current[kind] = stamp
        elif kind in ('sample', 'trigger'):
            _require('leave' not in current, '退场后仍有业务回调')
            if kind == 'sample' and row['metric'] == plan['metric']:
                current['readings'].append({'time': stamp, 'value': row['value']})
            elif kind == 'trigger' and row['event'] == plan['event']:
                current['events'].append({'time': stamp, 'seq': row['seq']})
            else:
                continue
            _require(_text(row['target']) and current.setdefault('target', row['target']) == row['target'], '同一场次混用业务目标')
        else:
            raise ValueError('未知业务记录类型：' + str(kind))
    return rounds


def _lifecycle(rounds):
    _require(len(rounds) >= 2, '同一进程缺少第二场任务')
    first, second = rounds[:2]
    _require('leave' in first and 'return' in first and first['enter'] < first['leave'] <= first['return'] < second['enter'],
             '缺少有序的退场、回站和重新进场证据')


def _network(host, client):
    _require(host['session'] == client['session'] and host['game_version'] == client['game_version']
             and host['executable_sha256'] == client['executable_sha256'], '两端 Lab 会话、版本或游戏程序不一致')
    _require((host['pid'], host['process_created']) != (client['pid'], client['process_created']), '同一进程不能充当两端')
    h, c = host['rounds'][0], client['rounds'][0]
    _require(h['round'] == c['round'] and h['target'] == c['target'], '不同业务场次或目标')
    _require(h['events'][0]['time'] < c['enter'] < _utc(host['exited_at']), '无客机迟加入证据（须在房主实际触发后加入）')
    sent = {e['seq']: e['time'] for e in h['events'] if e['time'] >= c['enter']}
    for event in c['events']:
        _require(event['seq'] in sent and sent[event['seq']] <= event['time'], '客机事件未匹配加入后的房主事件或时间倒置')
    return [e['seq'] for e in c['events']]


def _retail(mod, plan, role, run_id, pak, since, now, pin, detail):
    from commands.lab import verified_report
    from commands.lab_files import Run
    lab = Run(mod.name, run_id)
    root = lab.root
    run = verified_report(mod.name, run_id)
    pin(lab.report)
    _require(not run.get('scene_probe'), 'UE4SS 诊断场次不能作为正式业务验收，请使用实际 MintCat 部署场次')
    detail.update({k: run[k] for k in ('run_id', 'role', 'game_version', 'session', 'pid', 'process_created',
                                       'started_at', 'exited_at', 'exit_code', 'executable_sha256', 'pak_sha256',
                                       'deployed_files', 'profile_id')})
    _require(run['mod'] == mod.name and run['run_id'] == run_id and run['role'] == role, 'Lab 模组、场次或端别不符')
    _require(run['deployed'] is True and run['launched'] is True and run['pak_sha256'] == pak, '未确认部署、启动或并非本包')
    _require(_text(run['game_version']) and plan['game_version'] in (None, run['game_version']), '未记录或不匹配的游戏版本')
    _require(_text(run['session']) and run['pid'] and run['process_created'], '缺少进程或会话身份')
    _require(run['exit_code'] == 0 and not any(e['kind'] == 'crash' for e in run['evidence']), '进程未正常结束或存在崩溃证据')
    start, end = _utc(run['started_at']), _utc(run['exited_at'])
    _require(since <= start < end <= _utc(run['reported_at']) <= now, 'Lab 场次早于计划或包、已过期或时间异常')
    # A log may be captured repeatedly. Read only its last snapshot, not all prefixes.
    latest = {}
    for item in run['evidence']:
        if item['kind'] not in ('log', 'save'):
            continue
        source = item['source']
        captured = _utc(item['captured_at'])
        if source not in latest or captured >= _utc(latest[source]['captured_at']):
            latest[source] = item
    detail['rounds'] = []
    probe = mod.generator == 'trace' or (mod.generator == 'watch' and mod.data.get('capture'))
    slot = ('DRGTrace_' if mod.generator == 'trace' else 'DRGWatch_') + mod.name + '.sav'
    for source, item in latest.items():
        if probe:
            if item['kind'] != 'save' or Path(source).name != slot:
                continue
        elif item['kind'] != 'log':
            continue
        path = (root / item['path']).resolve(strict=True)
        _require(root.resolve() in path.parents, 'Lab 证据越界')
        modified = item['mtime_ns'] / 1e9
        _require(start <= modified <= _utc(item['captured_at']) <= now, '旧证据或取证时间不符：' + source)
        if probe:
            _require(role == 'solo' and modified <= end, '逐事件槽只能证明进程内的单机读数')
            rounds = [_slot(mod, plan, path, True)]
        else:
            rounds = _rounds(_log_rows(path, mod, plan, run, modified), plan)
        if rounds:
            _require(not detail['rounds'], '发现多个业务来源，拒绝拼接或择优取证')
            detail.update(source=source, path=item['path'], sha256=item['sha256'],
                          captured_at=item['captured_at'], mtime_ns=item['mtime_ns'], rounds=rounds)
    _require(detail['rounds'], '缺少本次业务日志或实机事件槽，截图、SDK、空日志不能替代')


def _assess(mod, folder, request, collecting):
    now = datetime.now(timezone.utc)
    files = {}
    levels = {}
    result = {'mod': mod.name, 'collection': folder.name, 'reported_at': now.isoformat(),
              'collected_at': request['collected_at'], 'files': files, 'levels': levels, 'runs': {},
              'required_passed': False, 'business_passed': False}

    def pin(path):
        key = path.relative_to(ROOT).as_posix()
        item = {'mtime_ns': path.stat().st_mtime_ns, 'sha256': sha256(path)}
        files[key] = item
        _require(collecting or request['files'].get(key) == item, '原始证据已替换或不在采集记录中：' + key)
        _require(item['mtime_ns'] / 1e9 <= now.timestamp(), '证据时间在未来：' + key)
        return item['mtime_ns'] / 1e9

    def check(level, action):
        item = levels[level] = {'title': LEVELS[level], 'passed': False}
        try:
            action(item)
            item['passed'] = True
        except (OSError, KeyError, ValueError, RuntimeError, TypeError, OverflowError, subprocess.CalledProcessError) as exc:
            item['reason'] = str(exc)
        print('{} {}：{}'.format(level, item['title'], '通过' if item['passed'] else item['reason']))

    def sources(item):
        mod.check_sources()
        item['packages'] = mod.release + mod.declarations
        for package in item['packages']:
            pin(CONTENT / (package + '.uasset'))

    def package(item):
        pin(mod.receipt)
        pin(mod.pak)
        verify(mod)
        item['pak_sha256'] = files[mod.pak.relative_to(ROOT).as_posix()]['sha256']

    def solo(item):
        _require('solo' in request['lab'], '未提供 --solo Lab 场次')
        data = load('solo')
        item.update(_measure(plan, data['rounds'][0]['readings'], data['rounds'][0]['events']))

    def lifecycle(item):
        _require(levels['L4']['passed'], '第一场未取得有效单机业务证据')
        rounds = result['runs']['solo']['rounds']
        _lifecycle(rounds)
        item.update(_measure(plan, rounds[1]['readings'], rounds[1]['events']))

    def network(item):
        _require({'host', 'client'} <= request['lab'].keys(), '未同时提供 --host 和 --client Lab 场次')
        for role in ('host', 'client'):
            data = load(role)['rounds'][0]
            item[role] = _measure(plan, data['readings'], data['events'])
        item['matched_sequences'] = _network(result['runs']['host'], result['runs']['client'])

    def sdk(item):
        if mod.generator == 'manual':
            _require(levels['L1']['passed'], '无法核对当前源包与声明，拒绝 manual SDK 证明')
        sdk_since = max(since, *(v['mtime_ns'] / 1e9 for v in files.values()))
        _sdk(mod, plan, pin, sdk_since, item)

    def load(role):
        _require(levels['L3']['passed'], '缺少可核对的当前包')
        detail = result['runs'][role] = {}
        _retail(mod, plan, role, request['lab'][role], levels['L3']['pak_sha256'],
                max(since, mod.pak.stat().st_mtime, mod.receipt.stat().st_mtime), now.timestamp(), pin, detail)
        return detail

    try:
        path = _plan_path(mod)
        since = max(pin(path), pin(mod.path))
        plan = result['plan'] = read_json(path)
        _validate(plan)
        since = max(since, now.timestamp() - plan['max_age_hours'] * 3600)
        _require(since <= _utc(request['collected_at']) <= now.timestamp(), '采集已过期或早于计划和配方')
        check('L1', sources)
        check('L2', sdk)
        check('L3', package)
        check('L4', solo)
        check('L5', lifecycle)
        check('L6', network)
        result['required_passed'] = all(levels[k]['passed'] for k in plan['require'])
        result['business_passed'] = result['required_passed'] and bool(set(plan['require']) & {'L4', 'L5', 'L6'})
    except (OSError, KeyError, ValueError, RuntimeError, OverflowError) as exc:
        result['reason'] = str(exc)
        raise
    finally:
        if collecting:
            request['files'] = files
            (folder / 'Evidence.json').write_text(json_text(request), encoding='utf-8')
        report = folder / 'Report.json'
        report.write_text(json_text(result), encoding='utf-8')
        print('验收报告：', report)
    _require(result['required_passed'], '未满足必过层：' + ' '.join(k for k in plan['require'] if not levels[k]['passed']))
    print('业务验收通过' if result['business_passed'] else '仅指定的非零售层通过，未完成实机业务验收')


def collect_evidence(args):
    mod = Mod(args.id)
    _validate(read_json(_plan_path(mod)))
    if args.sdk:
        if mod.generator == 'manual':
            raise ValueError('禁止 --sdk 自动运行清单命令；请显式执行 acceptance-verify ID --commandlet 已审阅的名称。')
        _require(mod.generator in SDK_GENERATORS, '--sdk 需要 ' + '/'.join(SDK_GENERATORS))
        with exclusive(ue=True):
            check_modules(engine_dir())
            mod.check_sources()
            mod.run_generator(True)
    now = datetime.now(timezone.utc)
    folder = mod.work / 'Acceptance' / now.strftime('%Y%m%d-%H%M%S%f')
    folder.mkdir(parents=True)
    print('采集编号：', folder.name)
    lab = {key: getattr(args, key) for key in ROLES if getattr(args, key)}
    _assess(mod, folder, {'collected_at': now.isoformat(), 'lab': lab}, True)


def report_evidence(args):
    _require(re.fullmatch('[0-9]{8}-[0-9]{12}', args.collection), '采集编号格式不符')
    mod = Mod(args.id)
    folder = mod.work / 'Acceptance' / args.collection
    request = read_json(folder / 'Evidence.json')
    _require(isinstance(request, dict) and isinstance(request.get('files'), dict)
             and isinstance(request.get('lab'), dict) and 'collected_at' in request, '采集索引损坏')
    _assess(mod, folder, request, False)
