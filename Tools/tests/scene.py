"""Exercise the real scenario parser and offline visual evidence without sending any window input."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import struct
import zlib

from commands import lab_pixels, lab_preview, lab_scene, lab_windows
from commands.lab_files import digest
from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def _filtered_sample():
    # Independent RGBA fixture. Sub and Up filters, two changed channels, alpha differs from the Lab DIB.
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))

    header = struct.pack('>IIBBBBB', 2, 2, 8, 6, 0, 0, 0)
    rows = bytes([1, 10, 20, 30, 255, 30, 38, 30, 1, 2, 160, 60, 60, 0, 60, 52, 60, 0])
    return lab_pixels.SIGNATURE + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b'')


def _reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise RuntimeError('未拒绝异常预览：' + fn.__name__)


def _mailbox(directory):
    path = directory / 'SceneProbe.request'
    line = b'a' * 32 + b' frame\n'
    other = b'b' * 32 + b' frame\n'
    unlink = Path.unlink

    def busy(number):
        error = OSError('sharing violation')
        error.winerror = number
        return error

    path.write_bytes(line)
    attempts = []

    def transient(file):
        attempts.append(file)
        if len(attempts) == 1:
            raise busy(32)
        unlink(file)
    with patch.object(Path, 'unlink', transient):
        lab_scene._clear_request(path, line, float('inf'))
    require(attempts == [path, path] and not path.exists(), '共享冲突没有限于同一请求重试')

    def replaced(file):
        file.write_bytes(other)
        raise busy(32)
    path.write_bytes(line)
    with patch.object(Path, 'unlink', replaced):
        _reject(lab_scene._clear_request, path, line, float('inf'))
    require(path.read_bytes() == other, '误删后继请求')
    path.write_bytes(line)
    for code, deadline, calls in ((5, 1, 1), (32, 1, 2), (32, .1, 1)):
        with patch.object(Path, 'unlink', side_effect=busy(code)) as attempt, \
                patch.object(lab_scene.time, 'monotonic', side_effect=[0, 0.1, 1]):
            try:
                lab_scene._clear_request(path, line, deadline)
            except OSError as error:
                require(error.winerror == code and attempt.call_count == calls,
                        '只允许限时重试 WinError 32')
            else:
                raise RuntimeError('观察器清理吞掉了文件错误')
    path.unlink()


def preview_regression(directory):
    _mailbox(directory)
    scene = directory / 'Lens.json'
    sample = dict(name='Face', mode='sample', times=[0, .25], pitch=-90, distance=180)
    loop = dict(name='Walk', mode='loop', rate=1)
    once = dict(name='Pose', mode='once', rate=.5)
    settings = dict(capture='preview', video=False, mesh='/Game/Example/SK_Model', background=[40, 62, 75],
                    animation='/Game/Example/A_Pose', curves=['Blink'], bones=['Head'],
                    materials=[dict(slot=0, material='/Game/Example/MI_Paint')], views=[sample, loop, once])
    scene.write_text(json_text(settings), encoding='utf-8')
    _, parsed, _, size, probe, encoder = lab_scene.scenario(scene, None)
    require(probe and size == (640, 640) and not encoder and parsed == settings, '未按配置启用离屏采集或显式禁用录像')
    for bad in [dict(mesh='/Script/Engine.Actor'), dict(animation='/Game/Example/X_C'),
                dict(background=[1, 2, 300]), dict(background='ffmpeg'), dict(background=[1, 2, True]),
                dict(mesh='/Game/../X'), dict(animation='/Game/X.X'), dict(mesh='/Game/X\nquit'),
                dict(bones=['a', 'A']), dict(curves=['x"};error(1)']), dict(steps=[{'key': 'R'}]),
                dict(request='other.txt'), dict(script='x.lua'), dict(views=[dict(sample, actor='Actor')]),
                dict(materials=settings['materials'] * 2), dict(materials=[dict(slot=True, material='/Game/M')]),
                dict(views=[dict(sample, pitch=float('nan'))]), dict(views=[dict(sample, times=[1, .1])]),
                dict(views=[dict(once, rate=0)]), dict(views=[dict(loop, times=[0])]), dict(views=[sample, sample])]:
        _reject(lab_preview.settings, dict(settings, **bad))
    state = dict(role='solo', scene_probe=True, receipt=dict(kind='diagnostic', preview_sha256=digest(parsed)))
    lab_preview.check_binding(state, parsed, False)
    for wrong in (dict(state, role='client'), dict(state, scene_probe=False), dict(state, receipt=None),
                  dict(state, receipt=dict(state['receipt'], kind='mintcat'))):
        _reject(lab_preview.check_binding, wrong, parsed, False)
    _reject(lab_preview.check_binding, state, dict(parsed, rotation=0), False)
    _reject(lab_preview.check_binding, state, dict(capture='window'), False)
    _reject(lab_preview.check_binding, state, parsed, True)

    event = dict(index=1, length=1, frames=[], anomalies=[])
    for bad in ('2 1 0 0 1 2 3', '1 2 0 0 1 2 3', '1 1 0 1 2 3', '1 1 0 nan 1 2 3'):
        _reject(lab_preview.frame_data, bad, parsed, event)
    _reject(lab_preview.advance, sample, event, dict(position=.1), 15)
    for i, text in enumerate(('1 1 0 0 1 2 3', '1 2 .25 1.2 4 5 6')):
        frame = lab_preview.frame_data(text, parsed, event)
        require(lab_preview.advance(sample, event, frame, 15) == (i == 1), '时点未全部采到就结束')
        frame['file'] = 'Pose-{}.png'.format(i)
        rgb = bytes([10 + i, 20, 30]) * (640**2 - 1) + bytes(3)
        (directory / frame['file']).write_bytes(lab_pixels.png(640, 640, rgb))
        event['frames'].append(frame)
    lab_preview.summarize(event)
    require(event['weights']['Blink']['mean'] == .6 and event['weights']['Blink']['nonzero'] == 1 and
            event['weights']['Blink']['active_intervals'] == 1 and event['neutral_ratio'] == .5 and
            event['anomalies'][0]['reason'] == 'outside_unit_range' and
            event['frames'][1]['bones']['Head'] == [4, 5, 6], '权重或骨骼读回失真')
    # A successful mailbox reply alone is not a frame. Require the matching
    # UUID's complete PNG in this run and leave every other export alone.
    user = directory / 'User'
    user.mkdir()
    run = SimpleNamespace(root=directory)
    player = lab_scene.Playback(None, run, directory, {})
    reply = dict(replies=[dict(id='a' * 32)])
    expected = user / ('a' * 32 + '.png')
    foreign = user / ('b' * 32 + '.png')
    foreign.write_bytes((directory / 'Pose-0.png').read_bytes())
    _reject(player.read_frame, reply, False)
    expected.write_bytes(foreign.read_bytes()[:-1])
    _reject(player.read_frame, reply, False)
    expected.write_bytes(foreign.read_bytes() + b'\0\0')
    raw, _ = player.read_frame(reply, False)
    require(not expected.exists() and raw == foreign.read_bytes(), '实录取错 UUID、遗留导出或保留了分配器尾部')
    flat = directory / 'Flat.png'
    flat.write_bytes(lab_pixels.png(640, 640, bytes([11, 25, 81]) * 640**2))
    _reject(lab_preview.contact_sheet, directory, [dict(frames=[dict(file=flat.name)])])
    flat.unlink()
    lab_preview.contact_sheet(directory, [event])
    width, height, pixels, _ = lab_pixels.image(directory / 'Sheet.png')
    require((width, height) == (320, 160) and pixels[:3] == bytes([10, 20, 30]) and pixels[-3:] == bytes([11, 20, 30]),
            '拼图取帧或通道错配')
    event['completed'] = True
    capture = dict(parsed, views=[sample])
    (directory / 'Scenario.json').write_text(json_text(capture), encoding='utf-8')
    report = dict(completed=True, views=[event], anomalies=[])
    items = lab_scene._artifacts(run, directory, report, capture)
    require(report['completed'] and sum(i['kind'] == 'screenshot' for i in items) == 2, '应登记所有实录帧')
    (directory / 'Pose-1.png').unlink()
    lab_scene._artifacts(run, directory, report, capture)
    require(not report['completed'] and 'Pose-1.png' in report['error'] and report['anomalies'],
            '拼图后缺帧不能仍报完成')
    _reject(lab_preview.contact_sheet, directory, [event])
    edge, body, color = bytes(3), bytes([10, 20, 30]), bytes([20, 40, 60])
    require(lab_preview._fill(edge + body * 2 + edge, 2, color) == color + body * 2 + edge,
            '换底侵入了非连通区域')
    pulses = dict(frames=[dict(position=i, weights=dict(Blink=v)) for i, v in enumerate((0, .5, 1, 0, 1))],
                  anomalies=[])
    lab_preview.summarize(pulses)
    require(pulses['weights']['Blink']['active_intervals'] == 2 and pulses['neutral_ratio'] == .4,
            '连续活跃帧不能重复计作多个区间')

    turn = dict(length=80, effective_rate=1, frames=[])
    _reject(lab_preview.advance, loop, turn, dict(position=2), 15)
    for t in [.125] + [i / 4 for i in range(1, 320)] + [79.9]:
        frame = dict(position=t)
        require(not lab_preview.advance(loop, turn, frame, 15), '回绕之前提前完成一圈')
        turn['frames'].append(frame)
    require(lab_preview.advance(loop, turn, dict(position=.02), 15), '未识别长循环末端回绕')
    _reject(lab_preview.advance, once, turn, dict(position=.02), 15)
    _reject(lab_preview.advance, loop, turn, dict(position=79.9), 15)
    _reject(lab_preview.advance, loop, turn, dict(position=20), 15)
    slow = dict(length=1, effective_rate=.5, frames=[dict(position=.875)])
    require(lab_preview.advance(once, slow, dict(position=1), 15) and slow['frames'][0]['duration'] == .25,
            '半速非循环序列应按实际尾帧停止')


def regression(sdk, run):
    directory = sdk / 'SceneChecks'
    directory.mkdir()
    preview_regression(directory)
    motion = read_json(sdk / 'Examples/MotionScene.json')
    motion['video'] = False
    legacy = directory / 'Motion.json'
    legacy.write_text(json_text(motion), encoding='utf-8')
    run('lab-scene-check', str(legacy))
    run('lab-scene-check', str(directory / 'Lens.json'))
    example = read_json(sdk / 'Examples/PreviewScene.json')
    example['video'] = False
    path = directory / 'Preview.json'
    path.write_text(json_text(example), encoding='utf-8')
    run('lab-scene-check', str(path))
    run('preview', 'QAEntry', '--scene', str(path), '--run-id', 'NoProbe', '--source', str(directory),
        '--game-version', 'files-only', '--ue4ss', str(directory), reject=True)
    require(not (sdk / 'Saved/Modkit/Lab/QAEntry/NoProbe').exists(), '未提供观察器不能创建预览副本')
    run('lab-play', 'QAEntry', 'Offline-01', '--scenario', str(path), '--delay', '0', reject=True)
    baseline = directory / 'Base.png'
    actual = directory / 'Actual.png'
    baseline.write_bytes(lab_windows.png(2, 2, bytes([30, 20, 10, 0, 60, 50, 40, 0, 90, 80, 70, 0, 120, 110, 100, 0])))
    actual.write_bytes(_filtered_sample())
    compare = ('lab-compare', str(baseline), str(actual))
    first = directory / 'Mismatch'
    run(*compare, '--out', str(first), reject=True)
    result = read_json(first / 'Comparison.json')
    require(not result['matched'] and result['changed_pixels'] == 2 and result['changed_ratio'] == 0.5 and
            result['max_error'] == 100 and result['baseline_sha256'] == sha256(baseline) and
            result['actual_sha256'] == sha256(actual) and result['diff_sha256'] == sha256(first / 'Diff.png'),
            '像素差异或证据指纹错误')
    run(*compare, '--out', str(first), '--max-ratio', '1', reject=True)
    require(read_json(first / 'Comparison.json') == result, '覆盖了已有离线对照报告')
    roi = ('--roi', '0', '0', '2', '1')
    crop = directory / 'Crop'
    run(*compare, *roi, '--tolerance', '7', '--max-ratio', '0.5', '--out', str(crop))
    result = read_json(crop / 'Comparison.json')
    require(result['matched'] and result['pixels'] == 2 and result['changed_pixels'] == 1 and
            lab_pixels.image(crop / 'Diff.png')[:3] == (2, 1, bytes([0, 0, 0, 0, 8, 0])), 'ROI、比例或 RGB 通道错误')
    run(*compare, *roi, '--tolerance', '8', '--out', str(directory / 'Threshold'))
    run(*compare, '--roi', '1', '0', '2', '1', '--out', str(directory / 'Outside'), reject=True)
    run('lab-compare', str(baseline), str(crop / 'Diff.png'), '--out', str(directory / 'Resized'), reject=True)
    actual.write_bytes(actual.read_bytes()[:-1] + b'\0')
    run(*compare, '--out', str(directory / 'Corrupt'), reject=True)

    # UE 4.27 exports the allocation tail; discard only for private render targets.
    frame = lab_pixels.png(640, 640, bytes([24, 65, 113]) * 640**2)
    actual.write_bytes(frame + b'\x00\xde\xad')
    trimmed, pixels = lab_pixels.render_target(actual, True)
    require(trimmed == frame and pixels[-3:] == bytes([24, 65, 113]), '渲染目标颜色错误或编码包含未使用的内存')
    try:
        lab_pixels.image(actual)
    except ValueError:
        pass
    else:
        raise RuntimeError('普通对照图不得带有尾部数据')

    scenario = directory / 'Scene.json'
    steps = [{'wait': 0.2}, {'down': 'W'}, {'key': 'space', 'hold': 0.1}, {'up': 'w'}, {'equip': 3},
             {'click': [0.625, 0.79]}, {'fire': 0.3}, {'await': 'state', 'contains': 'playable', 'timeout': 5},
             {'assert': 'state', 'contains': 'LVL_Procedural'}, {'probe': 'init'},
             {'probe': 'third_person'}, {'shot': 'Pose', 'baseline': 'Base.png', 'roi': [0, 0, 2, 1],
                                        'tolerance': 8, 'max_ratio': 0.03}, {'probe': 'quit'}]
    scenario.write_text(json_text(dict(video=False, steps=steps)), encoding='utf-8')
    run('lab-scene-check', str(scenario))
    run('lab-play', 'QAEntry', 'Offline-01', '--scenario', str(scenario), '--delay', '0', reject=True)
    scenario.write_text(json_text(dict(video={'fps': 15}, steps=steps)), encoding='utf-8')
    run('lab-scene-check', str(scenario), '--ffmpeg', str(directory / 'missing.exe'), reject=True)
    for invalid in ([{'wait': True}], [{'wait': float('nan')}], [{'down': 'W'}], [{'up': 'W'}],
                    [{'down': 'W'}, {'key': 'w'}, {'up': 'W'}], [{'down': 'leftmouse'}, {'fire': 1}, {'up': 'leftmouse'}],
                    [{'key': 'Alt'}], [{'click': [1, 0.3]}], [{'equip': 0}], [{'wait': 1, 'pid': 7}],
                    [{'shot': 'CON'}], [{'shot': 'A'}, {'shot': 'a'}], [{'shot': 'A', 'baseline': '../Base.png'}],
                    [{'shot': 'A', 'tolerance': 1}], [{'probe': 'state\nquit'}], [{'await': 'init', 'contains': 'x'}],
                    [{'probe': 'quit'}, {'wait': 1}]):
        scenario.write_text(json_text(dict(video=False, steps=invalid)), encoding='utf-8')
        try:
            lab_scene.scenario(scenario, None)
        except ValueError:
            continue
        raise RuntimeError('未拒绝非法场景：' + str(invalid))
    scenario.write_text('{"steps":[],"steps":[{"wait":1}],"video":false}', encoding='utf-8')
    run('lab-scene-check', str(scenario), reject=True)

    scenario.write_text(json_text(dict(video=False, capture='motion', steps=[{'key': 'R'}])), encoding='utf-8')
    run('lab-scene-check', str(scenario), reject=True)

    scene = dict(completed=True, matched=True)
    live = dict(exit_code=None, exited_at=None, evidence=[])
    clean = dict(live, exit_code=0, exited_at='done')
    require(lab_scene.status(scene, live) == 'pending_exit' and lab_scene.status(scene, clean) == 'matched' and
            lab_scene.status(dict(scene, matched=None), clean) == 'recorded' and
            lab_scene.status(dict(scene, matched=False), live) == 'failed' and
            lab_scene.status(dict(scene, completed=False), clean) == 'failed' and
            lab_scene.status(scene, dict(clean, exit_code=1)) == 'failed' and
            lab_scene.status(scene, dict(clean, evidence=[{'kind': 'crash'}])) == 'failed',
            '未正常退场、崩溃、未完成或无基线的场景不能判定视觉对照通过')
