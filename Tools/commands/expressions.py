"""Generate a new AnimSequence and verify it with a fresh UE process."""
import json
import math
import os
from pathlib import Path
import shutil
import uuid

from commands.history import local
from core.context import plain
from core.engine import CONTENT, ROOT, WORK, check_modules, commandlet, engine_dir, exclusive, read_json
from core.mod import Mod, json_text, manifest_path, packages, sha256


def register(commands):
    command = commands.add_parser('expressions', help='复制自有动画，添加 Morph 表情曲线并重载验证')
    command.add_argument('id')
    command.add_argument('--config', type=Path, required=True, help='表情配方，见 Examples/Expressions.json')
    mode = command.add_mutually_exclusive_group()
    mode.add_argument('--verify-only', action='store_true', help='只校验已保存的目标动画，不改资产')
    mode.add_argument('--update-skeleton', action='store_true', help='允许在备份后补存自有骨架缺失的 Morph 映射')
    command.set_defaults(handler=_run)


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('表情配方包含重复字段。')
    return obj


def _number(value):
    return type(value) in (int, float) and 0 <= value <= 3.4028234e38


def _recipe(path):
    data = json.loads(local(ROOT / path, '.json').read_text(encoding='utf-8-sig'), object_pairs_hook=_unique)
    required = {'source', 'target', 'mesh', 'skeleton', 'expressions'}
    if not isinstance(data, dict) or not required <= data.keys() <= required | {'minNeutral', 'duration'}:
        raise ValueError('配方需要 source、target、mesh、skeleton、expressions，可选 minNeutral、duration。')
    if 'duration' in data and (not _number(data['duration']) or not data['duration']):
        raise ValueError('顶层 duration 必须是大于 0 的动画秒数。')
    if not _number(data.setdefault('minNeutral', 0)) or data['minNeutral'] > 1:
        raise ValueError('minNeutral 应为 0 到 1 的数。')
    pulses = data['expressions']
    if not isinstance(pulses, list) or not pulses:
        raise ValueError('expressions 必须是非空数组。')
    for p in pulses:
        if (not isinstance(p, dict) or p.keys() != {'name', 'start', 'duration', 'fade'} or
                not isinstance(p['name'], str) or p['name'].strip().lower() in ('', 'none') or
                p['name'] != p['name'].strip() or '\0' in p['name'] or
                not all(_number(p[k]) for k in ('start', 'duration', 'fade')) or
                not 0 < 2 * p['fade'] <= p['duration']):
            raise ValueError('每项需要 Morph 名 name 和秒数 start ≥ 0、0 < fade ≤ duration / 2。')
    pulses.sort(key=lambda p: p['start'])
    end = 0
    for p in pulses:
        if p['start'] < end and not math.isclose(p['start'], end, rel_tol=1e-15):
            raise ValueError('表情区间不能重叠：' + p['name'])
        end = p['start'] + p['duration']
    return data


def _assets(name, data, verify):
    manifest = manifest_path(name)
    mod = Mod(name) if manifest.is_file() else None
    overrides = mod.overrides if mod and mod.generator == 'manual' else []
    files = {}
    for key in ('source', 'mesh', 'skeleton', 'target'):
        value = data[key]
        if not isinstance(value, str) or not value.startswith('/Game/'):
            raise ValueError(key + ' 必须为 /Game/ 下的自有包长名。')
        package = packages([value[6:]])[0]
        if not package.startswith(name + '/') and package not in overrides:
            raise ValueError('仅接受自有目录或 manual 已列的自制覆盖包：' + value)
        path = plain(CONTENT)
        for part in (package + '.uasset').split('/'):
            path = plain(path / part)
        if path in files.values():
            raise ValueError('源、目标、骨架和网格必须是不同的包。')
        files[key] = path
        if any(plain(path.with_suffix(ext)).exists() for ext in ('.uexp', '.ubulk', '.uptnl', '.umap')):
            raise ValueError('不支持拆分包、地图或同名旁文件：' + str(path))
        if key == 'target' and not verify:
            if path.exists():
                raise ValueError('拒绝覆盖已有动画，请换新目标名或使用 --verify-only：' + str(path))
        elif not path.is_file() or not path.stat().st_size or path.stat().st_nlink != 1 or Mod._virtual(path):
            raise ValueError('需要可编辑的自有源包，非硬链接、虚拟声明或空文件：' + str(path))
    return files


def _unchanged(path, digest):
    if sha256(plain(path)) != digest:
        raise ValueError('文件已被外部改动，拒绝覆盖，请检查备份：' + str(path))


def _run(args):
    data = _recipe(args.config)
    with exclusive(ue=True):
        files = _assets(args.id, data, args.verify_only)
        check_modules(engine_dir())
        folder = plain(plain(WORK / args.id) / 'Expressions') / uuid.uuid4().hex
        folder.mkdir(parents=True)
        recipe = folder / 'Recipe.json'
        recipe.write_text(json_text(data), encoding='utf-8')
        flags = ('-nullrhi', '-Recipe=' + recipe.as_posix())
        before = {k: sha256(p) for k, p in files.items() if k != 'target' or args.verify_only}
        expected = before.copy()
        rig, target = files['skeleton'], files['target']
        pending, clip = folder / 'Rig.uasset', folder / 'Clip.uasset'
        backup = folder / 'OriginalSkeleton.uasset'
        changed = created = False
        try:
            if not args.verify_only:
                update = ['-UpdateSkeleton'] if args.update_skeleton else []
                commandlet('DRGExpressions', folder / 'Generate.log', *flags, '-Generate', *update,
                           marker='DRG_EXPRESSIONS_STAGED')
                if any(p.suffix in ('.uexp', '.ubulk', '.uptnl') for p in folder.iterdir()):
                    raise ValueError('生成器输出拆分包，拒绝安装。')
                expected['target'] = sha256(clip)
                if pending.exists():
                    if not args.update_skeleton:
                        raise ValueError('未授权更新骨架。')
                    expected['skeleton'] = sha256(pending)
                    shutil.copy2(rig, backup)
                    _unchanged(backup, before['skeleton'])
                    print('骨架原件备份：', backup, flush=True)
                    _unchanged(rig, before['skeleton'])
                    pending.replace(rig)
                    changed = True
                target.parent.mkdir(parents=True, exist_ok=True)
                # Atomic create, never replace. Keep the candidate until the new process exits.
                os.link(clip, target)
                created = True
            commandlet('DRGExpressions', folder / 'Verify.log', *flags, '-Verify', marker='DRG_EXPRESSIONS_OK')
            report = read_json(folder / 'Measurements.json')
            if report.get('target') != data['target'] or not report.get('playback'):
                raise ValueError('本次重载未返回目标网格权重。')
            for key, path in files.items():
                _unchanged(path, expected[key])
            report.update(recipe=data, sha256=expected, verifyOnly=args.verify_only,
                          originalSkeletonSha256=before['skeleton'], backup=backup.name if changed else None)
            output = folder / 'Report.json'
            if created:
                clip.unlink()
            output.write_text(json_text(report), encoding='utf-8')
        except BaseException:
            if created:
                _unchanged(target, expected['target'])
                target.unlink()
            if changed:
                _unchanged(rig, expected['skeleton'])
                _unchanged(backup, before['skeleton'])
                shutil.copy2(backup, pending)
                pending.replace(rig)
            raise
        print('表情重载通过，中性占比 {:.2%}：{}'.format(report['neutral'], output))
