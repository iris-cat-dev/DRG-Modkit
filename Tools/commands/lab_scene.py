"""Replay declarative input in an existing Lab run. A visual result is not an acceptance verdict."""
import json
import os
from pathlib import Path
import threading
import time
import uuid

from commands import lab_pixels, lab_preview, lab_video, lab_windows
from commands.lab_files import EXE, Run, check, copy_new, file_lock, locked, now, relative, safe, token, write_json
from core.mod import sha256

PROBES = ('state', 'first_person', 'third_person', 'front_camera', 'init', 'quit')
ACTIONS = {
    'wait': (), 'down': (), 'up': (), 'key': ('hold',), 'equip': ('hold',), 'fire': (), 'click': ('hold',),
    'shot': ('baseline', 'roi', 'tolerance', 'max_ratio'), 'probe': ('timeout',),
    'await': ('contains', 'timeout'), 'assert': ('contains', 'timeout')
}


def register(commands, command):
    parser = command('play', play, '在已启动的本次隔离前台窗口执行场景、录像和视觉对照')
    parser.add_argument('--scenario', type=Path, required=True, help='场景 JSON')
    parser.add_argument('--delay', type=float, default=3, help='切换到游戏窗口的秒数，默认 3')
    parser.add_argument('--focus', action='store_true', help='仅开场时激活已核实的本次游戏窗口')
    parser.add_argument('--ffmpeg', type=Path, help='支持 libx264 的 ffmpeg 路径，默认从 PATH 查找')
    parser = commands.add_parser('lab-scene-check', help='不启动游戏，检查场景、基线和录像依赖')
    parser.add_argument('scenario', type=Path)
    parser.add_argument('--ffmpeg', type=Path)
    parser.set_defaults(handler=preflight)
    parser = commands.add_parser('lab-compare', help='离线比较等尺寸 PNG，输出绝对 RGB 差异图与误差报告')
    parser.add_argument('baseline', type=Path)
    parser.add_argument('actual', type=Path)
    parser.add_argument('--out', type=Path, required=True, help='新目录')
    parser.add_argument('--roi', nargs=4, type=int, metavar=('X', 'Y', 'W', 'H'))
    parser.add_argument('--tolerance', type=int, default=0, help='允许的逐通道绝对误差，默认 0')
    parser.add_argument('--max-ratio', type=float, default=0, help='允许的超差像素比例，默认 0')
    parser.set_defaults(handler=offline)


def offline(args):
    folder = safe(args.out.absolute())
    folder.mkdir(parents=True)
    result = lab_pixels.compare(args.baseline.absolute(), args.actual.absolute(), folder / 'Diff.png',
                                args.roi, args.tolerance, args.max_ratio)
    write_json(folder / 'Comparison.json', result)
    print(folder / 'Comparison.json', '超差像素 {changed_pixels}/{pixels}，最大通道误差 {max_error}'.format(**result))
    check(result['matched'], '超差像素比例超过阈值，见 Diff.png。')


def _object(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), '场景 JSON 中有重复字段。')
    return obj


def _seconds(value):
    check(type(value) in (int, float) and 0 < value <= 600, '等待、按住或超时秒数须大于 0 且不超过 600。')
    return value


def _key(action, value):
    if action == 'equip':
        check(type(value) is int and 1 <= value <= 9, 'equip 需要数字键 1–9。')
        return str(value)
    if action in ('fire', 'click'):
        return 'LEFTMOUSE'
    check(isinstance(value, str) and value.isascii() and
          (value.upper() in lab_windows.KEYS or value.upper() in lab_windows.MOUSE), '不支持的按键：' + str(value))
    return value.upper()


def _action(step):
    check(isinstance(step, dict), '每一步需要一个对象。')
    actions = step.keys() & ACTIONS.keys()
    check(len(actions) == 1, '每一步需要且仅允许一个动作：' + ', '.join(ACTIONS))
    action, = actions
    check(set(step) <= {action, *ACTIONS[action]}, '动作含未知字段：' + str(step))
    return action


def scenario(path, ffmpeg):
    raw = safe(path.absolute()).read_bytes()
    data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_object)
    check(isinstance(data, dict), '场景 JSON 须为对象。')
    video = data.get('video', {})
    if video is not False:
        check(isinstance(video, dict) and set(video) <= {'fps', 'crf'}, 'video 需要 {fps, crf} 或 false。')
        fps, crf = video.get('fps', 15), video.get('crf', 20)
        check(type(fps) is int and 1 <= fps <= 60 and type(crf) is int and 0 <= crf <= 51,
              'fps 需为 1–60 整数，crf 需为 0–51 整数。')
    if data.get('capture') == 'preview':
        lab_preview.validate(data)
        return raw, data, {}, (640, 640), True, None if video is False else lab_video.encoder(ffmpeg)
    check(set(data) <= {'steps', 'video', 'capture'} and isinstance(data.get('steps'), list) and
          1 <= len(data['steps']) <= 1000, '场景需要 1–1000 个 steps，可选 video。')
    held, names = set(), set()
    baselines = {}
    check(data.get('capture', 'window') in ('window', 'motion'), 'capture 只能是 window 或 motion。')
    motion = data.get('capture') == 'motion'
    probe = motion
    size = (640, 640) if motion else None
    for index, step in enumerate(data['steps'], 1):
        action = _action(step)
        value = step[action]
        if motion:
            check(action in ('shot', 'wait') or step.get('probe') == 'quit', '动作预览仅支持 wait、shot 和结尾 quit。')
        if action == 'wait':
            _seconds(value)
        elif action == 'shot':
            check(isinstance(value, str) and token(value).lower() not in names, 'shot 名称无效或重复。')
            names.add(value.lower())
            if 'baseline' not in step:
                check(len(step) == 1, '需要 baseline 才可指定视觉阈值或 roi。')
                continue
            name = step['baseline']
            check(isinstance(name, str) and name.lower().endswith('.png'), 'baseline 需要相对 PNG 路径。')
            source = path.absolute().parent / relative(name)
            width, height, _, digest = lab_pixels.image(source)
            check(size is None or size == (width, height), '同一场景的基线尺寸不一致。')
            size = width, height
            check('roi' not in step or step['roi'] is not None, 'roi 不可为空。')
            lab_pixels.options(step.get('roi'), step.get('tolerance', 0), step.get('max_ratio', 0), width, height)
            baselines[value] = source, digest
        elif action in ('probe', 'await', 'assert'):
            probe = True
            check(value in PROBES, '未登记的观察器命令：' + str(value))
            check(value != 'quit' or index == len(data['steps']), 'quit 只能是最后一步。')
            if action != 'probe':
                match = step.get('contains')
                check(value == 'state' and isinstance(match, str) and match.strip() and '\n' not in match,
                      'await/assert 只读 state，须提供非空 contains。')
            _seconds(step.get('timeout', 5))
        else:
            key = _key(action, value)
            check((key in held) == (action == 'up'), '重复按下或未按下即释放：' + key)
            if action == 'down':
                held.add(key)
            elif action == 'up':
                held.remove(key)
            elif action == 'fire':
                _seconds(value)
            else:
                if action == 'click':
                    check(isinstance(value, list) and len(value) == 2 and
                          all(type(n) in (int, float) and 0 <= n < 1 for n in value), 'click 为 [0,1) 的客户区比例 [x,y]。')
                _seconds(step.get('hold', 0.1))
    check(not held, '场景结束时未释放：' + ', '.join(sorted(held)))
    encoder = None if video is False else lab_video.encoder(ffmpeg)
    return raw, data, baselines, size, probe, encoder


def preflight(args):
    _, data, baselines, size, probe, encoder = scenario(args.scenario, args.ffmpeg)
    print('场景预检：{} 步，{} 个基线，客户区={}，需观察器={}，编码器={}'.format(
        len(data['views'] if data.get('capture') == 'preview' else data['steps']), len(baselines), size, probe, encoder))


def status(scene, state):
    if (not scene['completed'] or scene['matched'] is False or state['exit_code'] not in (None, 0) or
            any(item['kind'] == 'crash' for item in state['evidence'])):
        return 'failed'
    if not state['exited_at'] or state['exit_code'] is None:
        return 'pending_exit'
    return 'matched' if scene['matched'] else 'recorded'


def _clear_request(request, line, deadline):
    # The observer polls even after replying. On Windows Lua may still hold this
    # exact request open without FILE_SHARE_DELETE. Never unlink a successor.
    deadline = min(deadline, time.monotonic() + 0.5)
    while True:
        try:
            if not safe(request).is_file():
                return
            check(request.read_bytes() == line, '观察器请求已替换，拒绝删除。')
            request.unlink()
            return
        except OSError as error:
            if getattr(error, 'winerror', None) != 32 or time.monotonic() + .01 >= deadline:
                raise
            time.sleep(0.01)


class Playback:
    def __init__(self, window, run, folder, report):
        self.window, self.run, self.folder, self.report = window, run, folder, report
        self.origin = time.monotonic()
        self.recorder = None
        self.motion = False
        self.frame_lock = threading.Lock()

    def elapsed(self):
        return round(time.monotonic() - self.origin, 6)

    def guard(self):
        if self.motion:
            # Offscreen readback uses the game mailbox only. No desktop capture or keyboard input.
            check(lab_windows.process_created(self.report['pid'], self.run.game / EXE) == self.report['process_created'],
                  '动作预览进程身份变化。')
        else:
            self.window.verify()
        if self.recorder:
            self.recorder.check()

    def wait(self, seconds):
        deadline = time.monotonic() + seconds
        while True:
            self.guard()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(remaining, 0.03))

    def request(self, command, deadline, event):
        directory = self.run.root / 'User'
        request = safe(directory / 'SceneProbe.request')
        key = uuid.uuid4().hex
        line = '{} {}\n'.format(key, command).encode('ascii')
        temp = safe(directory / (key + '.tmp'))
        check(not request.exists(), '观察器已有未处理请求，不覆盖。')
        # A shared reply can be pending deletion between two Windows stat calls.
        # Publish once per UUID so the link check never races replacement.
        reply = safe(directory / (key + '.reply'))
        check(not reply.exists(), '本次观察器回复路径已占用。')
        with temp.open('xb') as stream:
            stream.write(line)
        try:
            self.guard()
            temp.rename(request)  # Windows: atomic and fails if another request appeared.
            try:
                while True:
                    if reply.is_file():
                        with safe(reply).open('rb') as stream:
                            raw = stream.read(4097)
                        check(raw.startswith(key.encode('ascii') + b' ') and len(raw) <= 4096 and
                              len(raw.splitlines()) == 1, '观察器回复 ID 不符、不是单行或过长。')
                        status_text, _, value = raw[33:].decode('utf-8').rstrip('\r\n').partition(' ')
                        event.setdefault('replies', []).append(dict(id=key, status=status_text, value=value,
                                                                   seconds=self.elapsed()))
                        safe(reply).unlink()
                        check(status_text == 'ok', '观察器拒绝请求：' + value)
                        return value
                    check(time.monotonic() < deadline, '观察器超时：' + command)
                    # A quit acknowledgement can race teardown of the verified HWND. No more input follows it.
                    if command != 'quit':
                        self.guard()
                    time.sleep(0.004 if self.motion else 0.03)
            finally:
                _clear_request(request, line, deadline)
        finally:
            if safe(temp).is_file() and temp.read_bytes() == line:
                temp.unlink()

    def motion_frame(self, screenshot=False):
        # One UUID per export. The video thread and still-frame steps share a single game-side mailbox.
        with self.frame_lock:
            event = self.report['motion']
            self.request('frame', time.monotonic() + 5, event)
            raw, rgb = self.read_frame(event, screenshot or not event.get('visible'))
            if rgb is not None:
                event['visible'] = True
                if screenshot:
                    return lab_pixels.png(640, 640, rgb)
            return raw

    def read_frame(self, event, pixels):
        path = safe(self.run.root / 'User' / (event['replies'][-1]['id'] + '.png'))
        check(path.is_file() and 0 < path.stat().st_size <= 4 * 640 * 640 + 65536, '动作预览未输出有效图像。')
        try:
            raw, rgb = lab_pixels.render_target(path, pixels)
            if rgb is not None:
                check(lab_pixels.has_contrast(rgb), '动作预览没有画面。')
            return raw, rgb
        finally:
            path.unlink()

    def execute(self, step, event):
        action = _action(step)
        value = step[action]
        self.guard()
        if action == 'wait':
            self.wait(value)
        elif action == 'shot':
            name = 'Shot-' + value + '.png'
            png = self.motion_frame(True) if self.motion else lab_windows.png(*self.window.size, self.window.capture())
            event.update(file=name, captured=self.elapsed())
            with safe(self.folder / name).open('xb') as stream:
                stream.write(png)
        elif action in ('probe', 'await', 'assert'):
            deadline = time.monotonic() + step.get('timeout', 5)
            while True:
                response = self.request(value, deadline, event)
                if action == 'probe' or step['contains'] in response:
                    return
                remaining = deadline - time.monotonic()
                check(action == 'await' and remaining > 0, '观察器状态不匹配：' + response)
                self.wait(min(remaining, 0.2))
                check(time.monotonic() < deadline, '等待观察器状态超时：' + step['contains'])
        else:
            key = _key(action, value)
            self.window.key(key, action != 'up', step.get('click'))
            if action not in ('down', 'up'):
                self.wait(value if action == 'fire' else step.get('hold', 0.1))
                self.window.key(key, False)

    def step(self, step):
        event = dict(step=step, start=self.elapsed(), completed=False)
        self.report['events'].append(event)
        try:
            self.execute(step, event)
            event['completed'] = True
        finally:
            event['end'] = self.elapsed()

    def record(self, data, encoder):
        if data.get('capture') == 'preview':
            self.motion = True
            return lab_preview.record(self, data, encoder)
        steps = data['steps']
        quit_last = steps[-1].get('probe') == 'quit'
        self.motion = data.get('capture') == 'motion'
        self.report.update(started_at=now(), hwnd=None if self.motion else self.window.hwnd,
                           size=(640, 640) if self.motion else self.window.size,
                           capture=data.get('capture', 'window'))
        try:
            if self.motion:
                self.report['motion'] = {}
                self.request('motion', time.monotonic() + 15, self.report['motion'])
            if encoder:
                self.recorder = lab_video.Recorder(self.window, self.folder, encoder, data.get('video', {}), self.origin,
                                                   self.motion_frame if self.motion else None)
                self.report['video'] = self.recorder.info
                check(self.recorder.ready.wait(10), '录像首帧超时。')
                self.recorder.check()
            for step in steps[:-1] if quit_last else steps:
                self.step(step)
            self.guard()
        finally:
            try:
                if self.window:
                    self.window.release()
            finally:
                if self.recorder:
                    self.recorder.close()
                    self.recorder = None
        if quit_last:
            self.step(steps[-1])
        self.report['duration'] = self.elapsed()


def _comparisons(folder, data, report):
    for step in data.get('steps', []):
        if 'baseline' not in step:
            continue
        name = step['shot'] + '.png'
        result = lab_pixels.compare(folder / ('Baseline-' + name), folder / ('Shot-' + name), folder / ('Diff-' + name),
                                    step.get('roi'), step.get('tolerance', 0), step.get('max_ratio', 0))
        report['comparisons'].append(result)
    if report['comparisons']:
        report['matched'] = all(r['matched'] for r in report['comparisons'])


def _artifacts(run, folder, report, data):
    from commands import lab
    preview = data.get('capture') == 'preview'
    outputs = {'Scenario.json': 'scenario', 'Video.mp4': 'video', 'Encoder.txt': 'encoder'}
    if preview:
        outputs.update(lab_preview.outputs(report))
        if data.get('video') is False:
            for name in ('Video.mp4', 'Encoder.txt', 'Frames.txt'):
                outputs.pop(name)
    for step in data.get('steps', []):
        if 'shot' in step:
            outputs['Shot-' + step['shot'] + '.png'] = 'screenshot'
        if 'baseline' in step:
            outputs['Baseline-' + step['shot'] + '.png'] = 'baseline'
            outputs['Diff-' + step['shot'] + '.png'] = 'diff'
    items = []
    missing = []
    for name, kind in outputs.items():
        path = safe(folder / name)
        if path.is_file() and (kind == 'encoder' or not preview or path.stat().st_size):
            items.append(lab.evidence_item(run, path, kind, 'Game/' + EXE, path.stat().st_mtime_ns))
        elif preview and kind != 'encoder':
            missing.append(name)
    if preview and report['completed']:
        views = report['views']
        if len(views) != len(data['views']) or any(
                not event['completed'] or not event['frames'] or
                (view['mode'] == 'sample' and len(event['frames']) != len(view['times']))
                for event, view in zip(views, data['views'])):
            missing.append('views/frames')
        if missing:
            report.update(completed=False, error='预览取证不完整：' + ', '.join(missing))
            report['anomalies'].append(report['error'])
    return items


def _commit(run, folder, report, data):
    from commands import lab
    report['finished_at'] = now()
    items = _artifacts(run, folder, report, data)
    path = folder / 'Scene.json'
    write_json(path, report)
    items.append(lab.evidence_item(run, path, 'scene', 'Game/' + EXE, path.stat().st_mtime_ns))
    summary = dict(report=(folder / 'Scene.json').relative_to(run.root).as_posix(),
                   completed=report['completed'], matched=report['matched'])
    with locked(report['mod'], report['run_id']) as latest:
        check(all(latest.state[k] == report[k] for k in ('pid', 'process_created', 'executable_sha256', 'pak_sha256')),
              '本次实验的启动记录已变化。')
        latest.state['evidence'].extend(items)
        latest.state.setdefault('scenes', []).append(summary)
        lab.publish(latest)
        result = status(summary, latest.state)
        print(folder / 'Scene.json', result, '（仅场景取证，退场后运行 lab-report）')
        return result


def play(args):
    from commands import lab
    check(os.name == 'nt', '零售场景仅支持 Windows；离线可用 lab-scene-check 和 lab-compare。')
    check(0 <= args.delay <= 60, '--delay 需要 0–60 秒。')
    raw, data, baselines, size, probe, encoder = scenario(args.scenario, args.ffmpeg)
    run = Run(args.id, args.run_id)
    # Serialize players, not the launcher's exit/collect operation. Never hold the ledger lock during video I/O.
    with file_lock(run.index.with_suffix('.scene.lock'), wait=False):
        state = lab.verified_report(args.id, args.run_id)
        check(state['mod'] == args.id and state['run_id'] == args.run_id and state['launched'] and
              not state['cleaned'] and not state['exited_at'] and state['exit_code'] is None,
              '需要本次 lab-launch 已核实且仍在运行的实例。')
        check(not probe or state.get('scene_probe') is True, '本场次没有启用观察器。')
        lab_preview.check_binding(state, data, args.focus)
        folder = safe(run.root / 'Evidence' / ('Scene-' + uuid.uuid4().hex))
        folder.mkdir(parents=True)
        with (folder / 'Scenario.json').open('xb') as stream:
            stream.write(raw)
        for name, (path, expected) in baselines.items():
            target = folder / ('Baseline-' + name + '.png')
            copy_new(path, target)
            check(sha256(target) == expected, '预检后基线发生变化：' + str(path))
        report = {k: state[k] for k in ('mod', 'run_id', 'pid', 'process_created', 'executable_sha256', 'pak_sha256',
                                        'session', 'role', 'game_version')}
        report.update(scope='visual_only', completed=False, matched=None, events=[], comparisons=[])
        try:
            motion = data.get('capture') in ('motion', 'preview')
            print('{} 秒后开始{}。'.format(args.delay, '离屏动作预览' if motion else '前台窗口测试'), flush=True)
            time.sleep(args.delay)
            window = None
            if not motion:
                if args.focus:
                    lab_windows.activate(state['pid'], state['process_created'], run.game / EXE)
                window = lab_windows.Window(state['pid'], state['process_created'], run.game / EXE)
                check(size is None or window.size == size, '窗口客户区与基线尺寸不一致，未发送输入。')
            Playback(window, run, folder, report).record(data, encoder)
            _comparisons(folder, data, report)
            report['completed'] = True
        except (Exception, KeyboardInterrupt) as error:
            report['error'] = '{}: {}'.format(type(error).__name__, error)
            raise
        finally:
            outcome = _commit(run, folder, report, data)
        check(outcome != 'failed', '场景差异超限或游戏异常退场，请查看实验报告。')
