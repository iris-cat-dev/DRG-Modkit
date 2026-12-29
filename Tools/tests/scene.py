"""Exercise the real scenario parser and offline visual evidence without sending any window input."""
import struct
import zlib

from commands import lab_pixels, lab_scene, lab_windows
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


def regression(sdk, run):
    directory = sdk / 'SceneChecks'
    directory.mkdir()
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
