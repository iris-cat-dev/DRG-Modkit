"""Offline, disposable UE4SS preview. Only typed data crosses into the fixed Lab observer."""
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time

from commands import lab_pixels
from commands.lab_files import check, digest, now, safe, token
from core.mod import sha256


CAMERA = {'yaw': (0, -360, 360), 'pitch': (0, -90, 90), 'distance': (200, 10, 5000),
          'height': (30, -1000, 1000), 'fov': (32, 5, 140), 'intensity': (10500, 0, 1000000)}


def register(commands):
    parser = commands.add_parser('preview', help='新建单机诊断副本，离屏实录骨骼动画、权重和多角度拼图（非 L4）')
    parser.add_argument('id', help='已构建的 Mod ID')
    parser.add_argument('--scene', dest='scenario', type=Path, required=True, help='capture: preview 的场景 JSON')
    parser.add_argument('--run-id', required=True, help='全新独立实验 ID')
    parser.add_argument('--source', required=True, help='干净 Steam 游戏根目录，仅读取')
    parser.add_argument('--game-version', required=True, help='人工核实的零售游戏版本')
    parser.add_argument('--ue4ss', required=True, type=Path, help='可信本地 UE4SS 发行目录')
    parser.add_argument('--ffmpeg', type=Path, help='支持 libx264 的 ffmpeg，录像默认查 PATH')
    parser.add_argument('--delay', type=float, default=18, help='启动后给启动地图的初始化秒数，默认 18')
    parser.set_defaults(handler=preview, role='solo', session=None, focus=False)


def preview(args):
    from commands import lab, lab_probe, lab_scene
    token(args.run_id)
    check(os.name == 'nt' and 0 <= args.delay <= 60, '仅支持 Windows，--delay 为 0–60 秒。')
    check(args.source.strip() and args.game_version.strip(), '须提供干净安装根目录和真实游戏版本。')
    args.preview = lab_scene.scenario(args.scenario, args.ffmpeg)[1]
    check(args.preview.get('capture') == 'preview', 'preview 仅支持 capture: preview。')
    lab_probe.distribution(args.ue4ss)
    lab.create(args)
    lab.diagnostic(args)
    lab.launch(args)
    lab.report(args)


def check_binding(state, data, focus):
    receipt = state.get('receipt') or {}
    if data.get('capture') == 'preview' or 'preview_sha256' in receipt:
        check(state.get('scene_probe') is True and state.get('role') == 'solo' and not focus and
              receipt.get('kind') == 'diagnostic' and data.get('capture') == 'preview' and
              receipt.get('preview_sha256') == digest(data), '仅限 preview 创建的同配置单机诊断场次，不接管窗口。')


def _number(value, low, high):
    return type(value) in (float, int) and low <= value <= high


def _asset(value):
    check(isinstance(value, str) and len(value) <= 240 and not value.lower().endswith('_c') and
          re.fullmatch(r'/(?:Game|Engine)(?:/[A-Za-z0-9_-]+)+', value),
          '请用 /Game/ 或 /Engine/ 下的资源包长名，不带后缀、类名或对象名：' + str(value))


def validate(data):
    check(data.get('capture') == 'preview' and set(data) <= {
        'capture', 'mesh', 'animation', 'rotation', 'materials', 'curves', 'bones', 'views', 'video', 'background'},
        'preview 仅允许网格、序列、朝向、材质、曲线、骨骼、视角、背景与录像配置。')
    if 'background' in data:
        color = data['background']
        check(isinstance(color, list) and len(color) == 3 and all(type(c) is int and 0 <= c <= 255 for c in color),
              'background 为 [红, 绿, 蓝]，每通道 0–255 整数。')
    _asset(data.get('mesh'))
    _asset(data.get('animation'))
    check(_number(data.get('rotation', -90), -360, 360), 'rotation 需要 -360–360 度。')
    materials = data.get('materials', [])
    check(isinstance(materials, list) and len(materials) <= 32, 'materials 为最多 32 个槽替换。')
    slots = set()
    for item in materials:
        check(isinstance(item, dict) and set(item) == {'slot', 'material'} and type(item['slot']) is int and
              0 <= item['slot'] < 256 and item['slot'] not in slots, '材质替换需要唯一槽号 0–255 和 material。')
        _asset(item['material'])
        slots.add(item['slot'])
    for field in ('curves', 'bones'):
        names = data.get(field, [])
        check(isinstance(names, list) and len(names) <= 32 and
              all(isinstance(n, str) and re.fullmatch(r'[a-zA-Z0-9_.-][a-zA-Z0-9_. -]{0,95}', n) and
                  n.strip() == n and n.lower() != 'none' for n in names) and
              len({n.lower() for n in names}) == len(names), field + ' 须为最多 32 个互异名称。')
    views = data.get('views')
    check(isinstance(views, list) and 1 <= len(views) <= 16, '需要 1–16 个 views。')
    seen = set()
    for view in views:
        check(isinstance(view, dict) and set(view) <= {*CAMERA, 'name', 'mode', 'times', 'rate'} and
              isinstance(view.get('name'), str) and token(view['name']).lower() not in seen, '视角名称重复或字段错误。')
        seen.add(view['name'].lower())
        for field, (default, low, high) in CAMERA.items():
            check(_number(view.get(field, default), low, high), '{} 需要 {}–{}。'.format(field, low, high))
        if view.get('mode') == 'sample':
            times = view.get('times')
            check('rate' not in view and isinstance(times, list) and 1 <= len(times) <= 1000 and
                  all(_number(t, 0, 3600) for t in times) and all(a < b for a, b in zip(times, times[1:])),
                  'sample 需要 1–1000 个严格递增的非负 times（秒），不能指定 rate。')
        else:
            check(view.get('mode') in ('loop', 'once') and 'times' not in view and _number(view.get('rate', 1), .01, 8),
                  '实时录制需要 loop 或 once，可给 rate 0.01–8，不能指定 times。')


def settings(data):
    """Serialize only validated arrays, literal numbers and quoted ASCII strings; no script or file parameter."""
    validate(data)
    values = {key: data.get(key, []) for key in ('materials', 'curves', 'bones')}
    defaults = {key: limits[0] for key, limits in CAMERA.items()}
    defaults.update(times=[], rate=1)
    values.update(mesh=data['mesh'], animation=data['animation'], rotation=data.get('rotation', -90),
                  views=[{**defaults, **view} for view in data['views']])

    def literal(value):
        if isinstance(value, list):
            return '{' + ','.join(literal(v) for v in value) + '}'
        if isinstance(value, dict):
            return '{' + ','.join(k + '=' + literal(v) for k, v in value.items()) + '}'
        return json.dumps(value, allow_nan=False)
    return literal(values)


def _numbers(text, count):
    fields = text.split()
    check(len(fields) == count, '观察器读数缺失或多余：' + text)
    values = list(map(float, fields))
    check(all(map(math.isfinite, values)), '观察器读数非有限值：' + text)
    return values


def frame_data(text, data, event):
    curves, bones = data.get('curves', []), data.get('bones', [])
    values = _numbers(text, 3 + len(curves) + 3 * len(bones))
    view, count, position = values[:3]
    check(view == event['index'] and count == len(event['frames']) + 1, '观察器视角错配、重复或跳帧。')
    check(0 <= position <= event['length'] + .0001, '实际播放位置超出序列。')
    points = values[3 + len(curves):]
    return dict(position=position, weights=dict(zip(curves, values[3:])),
                bones={key: points[3*i:3*i+3] for i, key in enumerate(bones)})


def advance(view, event, frame, fps):
    """Accept a turn only on a measured end-to-start wrap, never on elapsed wall time."""
    frames, length, position = event['frames'], event['length'], frame['position']
    if view['mode'] == 'sample':
        frame['requested'] = view['times'][len(frames)]
        check(abs(position - frame['requested']) <= .0002, '采样时点与实际位置不符。')
        return len(frames) + 1 == len(view['times'])
    rate = event['effective_rate']
    # Allow asynchronous export jitter, but never infer a loop from two far-apart poses.
    limit = min(length / 4, rate * max(.5, 3 / fps))
    if not frames:
        check(position <= limit, '动画开头已丢失。')
        return False
    delta = position - frames[-1]['position']
    wrapped = delta < 0
    if wrapped:
        check(view['mode'] == 'loop', '非循环序列意外回绕。')
        delta += length
    check(0 < delta <= limit + .0001, '播放停滞、跳帧或回绕位置异常：间隔 {:.5f} 秒。'.format(delta))
    frames[-1]['duration'] = delta / rate
    return wrapped or (view['mode'] == 'once' and position >= length - .0001)


def summarize(event):
    frames = event['frames']
    if not frames:
        return
    stats = event['weights'] = {}
    epsilon = event['active_epsilon'] = .0001
    event['neutral_ratio'] = (sum(all(abs(v) <= epsilon for v in f['weights'].values()) for f in frames) /
                              len(frames) if frames[0]['weights'] else None)
    for key in frames[0]['weights']:
        values = [frame['weights'][key] for frame in frames]
        peak = max(values)
        active = [abs(v) > epsilon for v in values]
        stats[key] = dict(count=len(values), minimum=min(values), maximum=peak,
                          mean=math.fsum(values) / len(values), nonzero=sum(v != 0 for v in values),
                          active_intervals=sum(on and (i == 0 or not active[i-1]) for i, on in enumerate(active)),
                          peak_position=frames[values.index(peak)]['position'])
        if not stats[key]['nonzero']:
            event['anomalies'].append({'curve': key, 'reason': 'all_zero'})
        if min(values) < 0 or peak > 1:
            event['anomalies'].append({'curve': key, 'reason': 'outside_unit_range'})


def _view(player, data, view, event, fps):
    reply = player.request('motion', time.monotonic() + 15, event)
    index, length, scale = _numbers(reply, 3)
    check(index == event['index'] and 0 < length <= 3600, '视角或序列长度不符。')
    rate = scale * view.get('rate', 1)
    event.update(length=length, rate_scale=scale, effective_rate=rate)
    if view['mode'] == 'sample':
        check(view['times'][-1] <= length + .0001, '采样时点超出序列长度。')
    else:
        check(rate > 0 and length / rate <= 600, '实时录制仅支持正向且单次不超过 600 秒的序列。')
    while True:
        start = time.monotonic()
        check(len(event['frames']) < 36000, '单视角采集帧数超过上限。')
        text = player.request('frame', start + 5, event)
        frame = frame_data(text, data, event)
        frame.update(id=event['replies'][-1]['id'], seconds=player.elapsed(),
                     file='Frame-{:02d}-{:05d}.png'.format(event['index'], len(event['frames']) + 1))
        raw, _ = player.read_frame(event, False)
        with safe(player.folder / frame['file']).open('xb') as stream:
            stream.write(raw)
        try:
            complete = advance(view, event, frame, fps)
        finally:
            event['frames'].append(frame)
        if complete:
            event['completed'] = True
            return
        if view['mode'] != 'sample':
            player.wait(max(0, start + 1 / fps - time.monotonic()))


def _fill(rgb, width, color):
    # Match the video filter's 4-connected, exact RGB flood from the upper-left corner.
    source, target = rgb[:3], bytes(color)
    if source == target:
        return rgb
    pixels = bytearray(rgb)
    stride = width * 3
    pending = [0]
    while pending:
        pos = pending.pop()
        if pixels[pos:pos+3] != source:
            continue
        pixels[pos:pos+3] = target
        if pos >= stride:
            pending.append(pos - stride)
        if pos + stride < len(pixels):
            pending.append(pos + stride)
        if pos % stride:
            pending.append(pos - 3)
        if (pos + 3) % stride:
            pending.append(pos + 3)
    return pixels


def contact_sheet(folder, events, color=None):
    # Each row follows one view. Keep first, last and up to six intermediate poses.
    rows = []
    for event in events:
        frames = event['frames']
        count = min(8, len(frames))
        names = [frames[round(i * (len(frames) - 1) / max(1, count - 1))]['file'] for i in range(count)]
        rows.append(names)
        event['sheet'] = names
    width, height = 160 * max(map(len, rows)), 160 * len(rows)
    sheet = bytearray(color or (0, 0, 0)) * (width * height)
    for row, names in enumerate(rows):
        for col, name in enumerate(names):
            w, h, rgb, _ = lab_pixels.image(folder / name)
            check(w == h == 640 and lab_pixels.has_contrast(rgb), '拼图源帧无画面或尺寸错误：' + name)
            if color is not None:
                rgb = _fill(rgb, w, color)
            for y in range(160):
                start = ((row * 160 + y) * width + col * 160) * 3
                pos = 4 * y * 640 * 3
                for c in range(3):
                    sheet[start+c:start+480:3] = rgb[pos+c:pos+1920:12]
    with safe(folder / 'Sheet.png').open('xb') as stream:
        stream.write(lab_pixels.png(width, height, sheet))


def _encode(folder, report, encoder, fps, crf):
    # Build from the same numbered, private PNGs, not another live sampler. Use
    # animation deltas for real playback; a seek sequence uses the requested fps.
    frames = [frame for event in report['views'] for frame in event['frames']]
    info = report['video'] = dict(file='Video.mp4', encoder=str(encoder), encoder_sha256=sha256(encoder),
                                  timing='animation', fps=fps, crf=crf, expected_frames=len(frames))
    with safe(folder / 'Frames.txt').open('x', encoding='ascii', newline='\n') as stream:
        stream.write('ffconcat version 1.0\n')
        for frame in frames:
            stream.write('file {}\nduration {:.9f}\n'.format(frame['file'], frame.get('duration', 1 / fps)))
    filters = []
    if 'background' in report:
        r, g, b = report['background']['rgb']
        filters = ['-vf', 'format=gbrp,floodfill=s0=-1:s1=-1:s2=-1:d0={}:d1={}:d2={}'.format(g, b, r)]
    command = [str(encoder), '-nostdin', '-hide_banner', '-loglevel', 'error', '-n', '-progress', 'pipe:1',
               '-f', 'concat', '-safe', '1', '-i', 'Frames.txt', '-an', '-vsync', '0', '-enc_time_base', '1:1000',
               *filters, '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', str(crf), '-pix_fmt', 'yuv420p',
               '-movflags', '+faststart', info['file']]
    with safe(folder / 'Encoder.txt').open('xb') as errors:
        result = subprocess.run(command, cwd=str(folder), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors)
    counts = re.findall(rb'^frame=(\d+)\s*$', result.stdout, re.M)
    info.update(exit_code=result.returncode, frames=int(counts[-1]) if counts else 0)
    check(not result.returncode and info['frames'] == len(frames) and safe(folder / info['file']).stat().st_size > 0,
          '录像失败或编码帧数与实录不符，请检查 Encoder.txt。')


def record(player, data, encoder):
    report = player.report
    report.update(started_at=now(), hwnd=None, size=(640, 640), capture='preview', views=[], anomalies=[])
    video = data.get('video') or {}
    fps = video.get('fps', 15)
    try:
        for index, view in enumerate(data['views'], 1):
            event = dict(index=index, name=view['name'], mode=view['mode'], frames=[], completed=False, anomalies=[])
            report['views'].append(event)
            try:
                _view(player, data, view, event, fps)
            finally:
                summarize(event)
    except (Exception, KeyboardInterrupt) as error:
        report['anomalies'].append(str(error) or 'interrupted')
        raise
    finally:
        # No input or external process termination on failure. Only our bound observer can quit the copy.
        try:
            player.step({'probe': 'quit'})
        except Exception as error:
            if not report['anomalies']:
                raise
            report['anomalies'].append('quit: ' + str(error))
    report['duration'] = player.elapsed()
    color = data.get('background')
    if color is not None:
        report['background'] = dict(rgb=color, method='top_left_exact_rgb_4_connected', raw_png_unchanged=True)
    contact_sheet(player.folder, report['views'], color)
    if encoder:
        _encode(player.folder, report, encoder, fps, video.get('crf', 20))


def outputs(report):
    yield 'Sheet.png', 'sheet'
    yield 'Frames.txt', 'timing'
    for event in report.get('views', []):
        for frame in event['frames']:
            yield frame['file'], 'screenshot'
