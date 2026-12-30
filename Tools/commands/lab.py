"""Retail lab: disposable copies only. A deployment or a screenshot is not an acceptance verdict."""
import os
from pathlib import Path
import subprocess
import time
import uuid

from commands import lab_mint, lab_preview, lab_probe, lab_scene, lab_windows
from commands.lab_files import (EXE, check, copy_new, digest, files, fingerprint, identity, locked, now,
                                relative, safe, stock_files, token, write_json)
from core.engine import read_json
from core.mod import Mod, sha256
from packaging.pack import verify


def register(commands):
    def command(name, handler, description):
        parser = commands.add_parser('lab-' + name, help=description)
        parser.add_argument('id', help='Mod ID')
        parser.add_argument('run_id', help='独立实验 ID')
        parser.set_defaults(handler=handler)
        return parser

    parser = command('create', create, '登记离线实验，或从干净 Steam 安装复制独立副本')
    parser.add_argument('--source', help='干净 Steam 游戏根目录，不复制 Saved')
    parser.add_argument('--game-version', help='人工核实的游戏版本，复制游戏时必填')
    parser = command('deploy', deploy, '在独立 MintCat 数据目录提交或续查部署')
    parser.add_argument('--mintcat', required=True, help='完整发行版 mintcat.exe 路径')
    parser.add_argument('--variant', choices=['steam'], default='steam')
    parser.add_argument('--approval-ref', help='经人工批准的本次 install-approval actionId')
    parser = command('diagnostic', diagnostic, '仅单机：在新副本登记独立 PAK 和本机 UE4SS，不作正式业务验收')
    parser.add_argument('--ue4ss', type=Path, required=True, help='可信本地 UE4SS 发行目录，不复制用户 Mods')
    parser = command('launch', launch, '启动并等待本次副本退出；捕获请另开终端')
    parser.add_argument('--role', choices=['solo', 'host', 'client'], default='solo')
    parser.add_argument('--session', help='同局标识，联机必填')
    parser.add_argument('--isolated-account', action='store_true', help='已使用独立测试账号并隔离云同步（联机必填）')
    parser.add_argument('--scenario', type=Path, help='启动后在本次前台窗口自动录制与执行场景')
    parser.add_argument('--ffmpeg', type=Path, help='场景录像用 ffmpeg.exe')
    parser.add_argument('--focus', action='store_true', help='仅开场时激活已核实的本次游戏窗口')
    parser.add_argument('--delay', type=float, default=18, help='启动后留给游戏初始化和获取焦点的秒数，默认 18')
    parser = command('capture', capture, '收集本次日志、转储、存档及进程前台窗口截图')
    parser.add_argument('--logs-only', action='store_true', help='仅取证据文件，不截图')
    parser.add_argument('--delay', type=int, default=3, help='截图前留给切回游戏的秒数，默认 3')
    command('report', report, '复核登记、部署和证据指纹，生成本次报告')
    for name, label in [('clean', '移出已登记且未变更的实验文件'), ('restore', '还原本次清理')]:
        parser = command(name, move, label + '（默认预览）')
        parser.set_defaults(clean=name == 'clean')
        parser.add_argument('--apply', action='store_true', help='执行列出的移动，不删除目录或覆盖现有文件')
    parser = command('purge', purge, '释放已移出的原版副本，保留审计证据（默认预览）')
    parser.add_argument('--apply', action='store_true', help='不可逆释放；执行后不可 restore')
    lab_scene.register(commands, command)
    lab_preview.register(commands)


def create(args):
    mod = Mod(args.id)
    version = (args.game_version or '').strip()
    check(bool(args.source) == bool(version), '--source 和 --game-version 必须一起提供。')
    inputs = [mod.path]
    pak_sha = None
    if args.source or mod.pak.exists() or mod.receipt.exists():
        verify(mod)
        inputs += [mod.pak, mod.receipt]
        pak_sha = read_json(mod.receipt)['sha256']
    source = Path(os.path.abspath(args.source)) if args.source else None
    names = stock_files(source) if source else []
    with locked(mod.name, args.run_id, create=True) as run:
        state = run.state = dict(mod=mod.name, run_id=args.run_id, owner=identity(run.root), root=str(run.root),
                                 created_at=now(), ready=False, owned={}, game_version=version or None,
                                 pak_sha256=pak_sha, deployed=False, deployed_files={}, receipt=None,
                                 executable_sha256=None, launched=False, role='solo', session=args.run_id,
                                 pid=None, process_created=None, started_at=None, exited_at=None, exit_code=None,
                                 cleaned=False, purged=False, stock=[], evidence=[])
        try:
            safe(run.data).mkdir()
            for item in inputs:
                run.copy(item, 'Input/' + item.name)
            if pak_sha:
                check(state['owned']['Input/' + mod.pak.name]['sha256'] == pak_sha, '复制中 PAK 已变更。')
            if source:
                for name in names:
                    run.copy(source / name, 'Game/' + name)
                    state['stock'].append(name)
                state['executable_sha256'] = state['owned']['Game/' + EXE]['sha256']
            state['ready'] = True
        finally:
            run.save()
        publish(run)


def check_game(run, pending=False):
    state = run.state
    check(state['ready'] and not state['cleaned'] and state['game_version'], '此实验没有可用的游戏副本。')
    run.verify()
    allowed = set(state['owned'])
    if pending:
        allowed.update('Game/' + name for name in lab_mint.plan_files(run))
    for path in files(run.game):
        name = path.relative_to(run.root).as_posix()
        check(name in allowed or name.startswith('Game/.mintcat-transactions/'), '副本含未登记文件：' + name)
    check(not safe(run.root / 'User').exists() and not safe(run.game / 'FSD/Saved').exists(),
          '隔离存档目录必须从空白开始。')


def deploy(args):
    with locked(args.id, args.run_id) as run:
        check(not run.state.get('scene_probe'), '此副本已安装诊断观察器，请创建新的正式场次。')
        check_game(run, run.state.get('apply_pending'))
        try:
            lab_mint.deploy(run, args)
        finally:
            publish(run)


def diagnostic(args):
    with locked(args.id, args.run_id) as run:
        check_game(run)
        try:
            lab_probe.install(run, args)
        finally:
            publish(run)


def launch(args):
    check(os.name == 'nt', '零售启动只支持 Windows。')
    check(args.role == 'solo' or (args.session and args.isolated_account),
          '联机需独立账号并隔离云同步，指定 --session 与 --isolated-account。')
    session = token(args.session or args.run_id)
    probe = False
    data = {}
    if args.scenario:
        check(0 <= args.delay <= 60, '--delay 需要 0–60 秒。')
        _, data, _, _, probe, _ = lab_scene.scenario(args.scenario, args.ffmpeg)
    with locked(args.id, args.run_id) as run:
        state = run.state
        check(state['deployed'] and not state['pid'], '需要本次实际部署回执；每次实验只启动一次。')
        check_game(run)
        check(digest(read_json(safe(run.report))) == state['report_digest'], '报告已变化。')
        check(not probe or state.get('scene_probe'), '含探针动作的场景需要 lab-diagnostic。')
        lab_preview.check_binding(state, data, args.focus)
        if state.get('scene_probe'):
            check(args.role == 'solo', '诊断观察器只能在单机副本使用。')
            lab_probe.audit(run)
        else:
            lab_mint.audit(run)
            lab_mint.Mint(run, state['mint']['cli']).check_active()
        exe = run.game / EXE
        user = run.root / 'User'
        logs = user / 'Logs'
        safe(logs).mkdir(parents=True)
        flags = ['-UserDir=' + user.as_posix() + '/', '-abslog=' + (logs / 'FSD.log').as_posix(),
                 '-windowed', '-forcelogflush', '-nosplash']
        if args.role == 'solo':
            flags.append('-nosteam')
        env = None
        if state.get('scene_probe'):
            flags.extend(['-sandbox', '-NoMovieStartup', '-unattended', '-MULTIHOME=127.0.0.1',
                          '-ResX=1280', '-ResY=720', '-WinX=100', '-WinY=80', '-dx11'])
            env = lab_probe.environment(user)
        state.update(role=args.role, session=session, started_at=now(), started_ns=time.time_ns(), flags=flags)
        child = subprocess.Popen([str(exe), *flags], cwd=str(exe.parent), env=env,
                                 creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        state['pid'] = child.pid
        try:
            state['process_created'] = lab_windows.process_created(child.pid, exe)
            check(child.poll() is None, '本次实例在验证进程身份前退出。')
            state['launched'] = True
        except (OSError, ValueError) as error:
            state['launch_error'] = str(error)
        run.save()
        publish(run)
        if state['launched']:
            print('实验 PID {}，另开终端运行 lab-capture {} {}。请在游戏内正常退出。'.format(
                  child.pid, args.id, args.run_id), flush=True)
        else:
            print('未核实进程身份，不要继续测试；仅等待原进程退出：', state['launch_error'], flush=True)
    scene_error = None
    if state['launched'] and args.scenario:
        try:
            lab_scene.play(args)
        except (Exception, KeyboardInterrupt) as error:
            scene_error = str(error) or '场景中断'
            print('场景失败：{}。请从本次游戏窗口退出，仍将记录退出码。'.format(scene_error), flush=True)
    while True:
        try:
            code = child.wait()
            exited_ns = time.time_ns()
            break
        except KeyboardInterrupt:
            print('请从本次游戏窗口退出；不会终止其他进程。', flush=True)
    with locked(args.id, args.run_id) as run:
        check(run.state['pid'] == child.pid and run.state['process_created'] == state['process_created'],
              '运行记录已被替换。')
        run.state.update(exit_code=code, exited_at=now(), exited_ns=exited_ns)
        run.save()
        collect(run)
        publish(run)
        check(state['launched'], state.get('launch_error', '未核实进程身份。'))
        check(code == 0, '游戏异常退出：{}，查看 Report.json 和 Evidence。'.format(code))
        check(scene_error is None, scene_error)


def evidence_item(run, path, kind, source, modified_ns):
    return dict(kind=kind, source=source, path=path.relative_to(run.root).as_posix(), sha256=sha256(safe(path)),
                mtime_ns=modified_ns, captured_at=now())


def evidence(run, path, kind, source, modified_ns):
    run.state['evidence'].append(evidence_item(run, path, kind, source, modified_ns))
    print(kind, path)


def collect(run):
    state = run.state
    seen = {(e['source'], e['mtime_ns']): e['sha256'] for e in state['evidence']}
    for folder in (run.root / 'User', run.game / 'FSD/Saved'):
        if not safe(folder).is_dir():
            continue
        for source in files(folder):
            suffix = source.suffix.lower()
            parts = {p.lower() for p in source.relative_to(folder).parts[:-1]}
            if 'crashes' in parts or suffix in ('.dmp', '.mdmp', '.wer'):
                kind = 'crash'
            elif suffix == '.log':
                kind = 'log'
            elif suffix == '.sav' and 'savegames' in parts:
                kind = 'save'
            else:
                continue
            meta = source.stat()
            if not meta.st_size or meta.st_mtime_ns < state['started_ns']:
                continue
            if kind != 'crash' and state.get('exited_ns') and meta.st_mtime_ns > state['exited_ns']:
                continue
            name = relative(source.relative_to(run.root).as_posix())
            previous = seen.get((name, meta.st_mtime_ns))
            if previous and previous == sha256(source):
                continue
            target = run.root / 'Evidence' / (uuid.uuid4().hex[:12] + '-' + source.name)
            copy_new(source, target)
            evidence(run, target, kind, name, meta.st_mtime_ns)
    run.save()


def capture(args):
    check(0 <= args.delay <= 60, '--delay 范围 0–60 秒。')
    if not args.logs_only:
        print('请切换到本次游戏窗口。', flush=True)
        time.sleep(args.delay)
    with locked(args.id, args.run_id) as run:
        state = run.state
        check(state['launched'] and not state['cleaned'] and not state.get('moving'), '没有本次实验运行记录。')
        if not args.logs_only:
            check(not state['exited_at'], '游戏已退出，只能用 --logs-only。')
            image = lab_windows.screenshot(state['pid'], state['process_created'], run.game / EXE)
            target = safe(run.root / 'Evidence' / (uuid.uuid4().hex + '.png'))
            target.parent.mkdir(exist_ok=True)
            with target.open('xb') as stream:
                stream.write(image)
            evidence(run, target, 'screenshot', 'Game/' + EXE, target.stat().st_mtime_ns)
            run.save()
        collect(run)
        publish(run)


def projection(state):
    keys = ('mod', 'run_id', 'created_at', 'ready', 'pak_sha256', 'game_version', 'executable_sha256',
            'installation_id', 'profile_id', 'profile_mod_id', 'deployed', 'deployed_files', 'receipt',
            'role', 'session', 'launched', 'launch_error', 'pid', 'process_created', 'started_at', 'exited_at', 'exit_code',
            'cleaned', 'purged', 'evidence', 'reported_at')
    result = {key: state.get(key) for key in keys}
    if state.get('scene_probe'):
        result['scene_probe'] = state['scene_probe']
    if state.get('scenes'):
        result['scenes'] = [dict(scene, status=lab_scene.status(scene, state)) for scene in state['scenes']]
    result['jobs'] = {cmd: {'id': op['result']['jobId'], 'state': op.get('status')}
                      for cmd, op in state.get('requests', {}).items() if 'jobId' in op.get('result', {})}
    return result


def publish(run):
    state = run.state
    if safe(run.report).exists():
        check(digest(read_json(run.report)) == state.get('report_digest'), '已有报告被修改，不覆盖。')
    state['reported_at'] = now()
    data = projection(state)
    write_json(run.report, data)
    state['report_digest'] = digest(data)
    run.save()
    print('{}；已部署={} 已启动={} 退出码={} 证据数={} 已移出={}'.format(
          run.report, state['deployed'], state['launched'], state['exit_code'], len(state['evidence']), state['cleaned']))


def review(run):
    state = run.state
    check(not state.get('moving'), '先完成被中断的清理或还原。')
    if state['deployed']:
        if state.get('scene_probe'):
            check(state['deployed_files'] == lab_probe.audit(run), '诊断部署证据与原回执不符。')
        else:
            check(state['receipt'] == state['applied']['receipt'] and state['deployed_files'] == lab_mint.audit(run),
                  '部署证据与原回执不符。')
        for name, expected in state['deployed_files'].items():
            path = 'Game/' + name
            check(fingerprint(run.owned(path, state['cleaned'])) == state['owned'][path] and
                  state['owned'][path]['sha256'] == expected, '实际部署文件已变化：' + name)
    for key, name in [('pak_sha256', 'Input/' + run.input.name), ('executable_sha256', 'Game/' + EXE)]:
        if state[key]:
            check(sha256(run.owned(name, state['cleaned'])) == state[key], '指纹已变更：' + name)
    if state['launched']:
        check(state['deployed'] and state['pid'] and state['process_created'] and state['started_at'],
              '没有完整的本次启动记录。')
    for item in state['evidence']:
        check(relative(item['path']).startswith('Evidence/') and
              sha256(safe(run.root / item['path'])) == item['sha256'], '证据已变化：' + item['path'])


def verified_report(mod, run_id):
    """Read a published Lab report and recheck its ledger, raw receipts and local evidence bytes."""
    with locked(mod, run_id) as run:
        data = read_json(safe(run.report))
        check(data == projection(run.state) and digest(data) == run.state['report_digest'], '报告与实验登记不符。')
        review(run)
        return data


def report(args):
    with locked(args.id, args.run_id) as run:
        review(run)
        publish(run)
        for scene in run.state.get('scenes', []):
            outcome = lab_scene.status(scene, run.state)
            print(scene['report'], outcome, '（场景取证，不判定业务验收）')
        check(all(lab_scene.status(s, run.state) != 'failed' for s in run.state.get('scenes', [])),
              '存在场景失败、图像差异超限或游戏异常退场，详见 Report.json。')


def move(args):
    with locked(args.id, args.run_id) as run:
        run.move(args.clean, args.apply)
        if args.apply:
            publish(run)


def purge(args):
    with locked(args.id, args.run_id) as run:
        review(run)
        check(digest(read_json(safe(run.report))) == run.state['report_digest'], '报告已变化。')
        run.purge(args.apply)
        if args.apply:
            publish(run)
