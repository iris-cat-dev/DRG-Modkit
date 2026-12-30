"""Review shipped cosmetic assets and their direct imports, not a platform classifier."""
from pathlib import Path
import re
import subprocess
import tempfile

from analysis.assets import extract, package_file, studio, summarize
from analysis.diff import Snapshot, delta, package_name, reference
from core.engine import read_json
from core.mod import ENTRIES, Mod, json_text


SCOPE = '本地静态复核；不推断平台分级，不保证通过 Verified。导入不证明执行，动态加载和实际碰撞需另查。'
PRESENTATION = {'/Script/Engine.' + name for name in (
    'StaticMesh', 'SkeletalMesh', 'Skeleton', 'MorphTarget', 'AnimSequence', 'PoseAsset',
    'Material', 'MaterialInstanceConstant', 'Texture2D', 'TextureCube', 'Texture2DArray',
    'CurveFloat', 'CurveVector', 'CurveLinearColor', 'SoundCue', 'SoundWave', 'ParticleSystem')}
GAMEPLAY = re.compile(r'/Script/GameplayAbilities(?:\.|$)|'
                      r'Damage|Health|GameMode|GameState|PlayerState|PlayerController|'
                      r'Inventory|Weapon|Ammo|Projectile|EnemyDescriptor|SpawnActor|SpawnManager|'
                      r'MissionControl|StatusEffect|AbilitySystem|GameplayEffect|InputAction|'
                      r'/Script/Engine\.(?:Pawn|Character|Controller|GameSession|PlayerInput)', re.I)


def inspect_document(doc):
    summary = summarize(doc)
    exports = []
    unknown = []
    for row, obj in zip(summary['exports'], doc['Exports']):
        if 'RawExport' in obj.get('$type', ''):
            unknown.append('未解码导出：' + row['name'])
        if row['outer'] or row['name'].startswith('Default__') or 'RF_ClassDefaultObject' in obj.get('ObjectFlags', ''):
            continue
        if not row['class']:
            unknown.append('无法解析顶层导出类型：' + row['name'])
        exports.append({key: row[key] for key in ('name', 'class', 'parent') if key in row})
    if not exports:
        unknown.append('无可识别的顶层资产导出')
    for function in summary['functions']:
        if not function['decoded']:
            unknown.append('未解码蓝图函数：' + function['name'])

    # A package dependency alone loses the native class or function after /Script/Engine.
    references, native = set(), set()
    for index, obj in enumerate(doc['Imports'], 1):
        target = reference(doc, -index)
        if GAMEPLAY.search(target) or obj['ClassName'].endswith('BlueprintGeneratedClass'):
            references.add(target)
        elif target.startswith(('/Script/FSD.', '/Script/FSDEngine.')):
            # A sound notify and its default object are one native dependency, not two gameplay changes.
            native.add(target.replace('.Default__', '.', 1))
    return {'exports': exports, 'dependencies': summary['dependencies'],
            'gameplayReferences': sorted(references), 'nativeReferences': sorted(native), 'unknown': unknown}


def decode(snapshot, path):
    stem = package_file(path)
    if sum(stem + ext in snapshot.entries for ext in ('.uasset', '.umap')) != 1 or stem + '.uexp' not in snapshot.entries:
        raise ValueError('缺少唯一包头或配套 .uexp')
    with tempfile.TemporaryDirectory(prefix='DRGCosmetic-') as tmp:
        folder = Path(tmp)
        asset = extract(snapshot.path, path, folder, snapshot.entries)
        raw = folder / 'asset.json'
        studio('json', asset, '--out', raw)
        return inspect_document(read_json(raw))


def scan(snapshot, cache):
    packages = {}
    for path, names in sorted(snapshot.packages.items()):
        # Share only exact path + all payload hashes, including optional sidecars.
        key = tuple(sorted((name, snapshot.entries[name]) for name in names))
        if key not in cache:
            try:
                cache[key] = decode(snapshot, path)
            except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError,
                    KeyError, IndexError, AttributeError, TypeError) as error:
                cache[key] = {'unknown': ['无法解码：' + str(error)]}
        packages[path] = cache[key]
    snapshot.check_unchanged()
    return inventory(snapshot.source, snapshot.entries, packages)


def inventory(source, entries, packages):
    risks, unknown, types = [], [], set()
    if source['mount'] != '../../../':
        unknown.append({'path': source['mount'], 'reason': '非标准挂载点'})
    for name in sorted(entries):
        if not package_name(name):
            unknown.append({'path': name, 'reason': '无法归入受支持的 UE 包'})
    for path, data in packages.items():
        leaf = path.rsplit('/', 1)[-1]
        if leaf in ENTRIES:
            risks.append({'path': path, 'kind': 'entry', 'evidence': leaf})
        for reason in data['unknown']:
            unknown.append({'path': path, 'reason': reason})
        for item in data.get('exports', []):
            cls = item['class']
            if not cls:
                continue
            types.add(cls)
            if cls.endswith(('BlueprintGeneratedClass', 'Blueprint')):
                kind = 'blueprint'
            elif cls == '/Script/Engine.PhysicsAsset':
                kind = 'physics-asset'
            elif cls in ('/Script/Engine.DataTable', '/Script/Engine.CurveTable', '/Script/Engine.World') or GAMEPLAY.search(cls):
                kind = 'gameplay-asset'
            elif cls not in PRESENTATION:
                unknown.append({'path': path, 'reason': '未覆盖的顶层类型：' + cls})
                continue
            else:
                continue
            risks.append({'path': path, 'kind': kind, 'evidence': cls})
        for target in data.get('gameplayReferences', []):
            risks.append({'path': path, 'kind': 'gameplay-reference', 'evidence': target})
        for target in data.get('nativeReferences', []):
            risks.append({'path': path, 'kind': 'native-reference', 'evidence': target})
    return {'source': source, 'packages': packages, 'types': sorted(types), 'risks': risks, 'unknown': unknown}


def difference(before, after):
    a, b = set(before), set(after)
    return {'added': sorted(b - a), 'removed': sorted(a - b)}


def compare(old, new, before, after):
    entries = {key: sorted(items) for key, items in delta(old, new).items()}
    touched = {package_name(name) for names in entries.values() for name in names}
    left, right = before['packages'], after['packages']
    paths = difference(left, right)
    paths['changed'] = sorted(left.keys() & right.keys() & touched)
    # An unreadable old package is not evidence that a type was absent.
    complete = all(group and all(item.get('exports') and all(e['class'] for e in item['exports'])
                                 for item in group.values()) for group in (left, right))
    return {'entries': entries, 'paths': paths,
            'types': difference(before['types'], after['types']) if complete else None}


def history(current, previous):
    known = {(r['path'], r['kind'], r['evidence']) for r in previous['risks']} if previous else set()
    for risk in current['risks']:
        path = risk['path']
        if not previous:
            status = 'uncompared'
        elif (path, risk['kind'], risk['evidence']) in known:
            status = 'existing'
        elif path in previous['packages'] and previous['packages'][path]['unknown']:
            status = 'unknown'
        else:
            status = 'added'
        risk['history'] = status


def audit(pak, previous=None):
    current = Snapshot(Path(pak).resolve(strict=True))
    cache = {}
    after = scan(current, cache)
    before = changes = None
    if previous is not None:
        path = Path(previous).resolve(strict=True)
        old = current if path == current.path else Snapshot(path)
        before = scan(old, cache)
        changes = compare(old.entries, current.entries, before, after)
    history(after, before)
    current.check_unchanged()
    unknown = after['unknown'] or (before and before['unknown'])
    status = 'unknown' if unknown else 'risk' if after['risks'] else 'no-findings'
    return {'scope': SCOPE, 'status': status, 'current': after, 'previous': before, 'changes': changes}


def check(args):
    mod = Mod(args.id)
    report = audit(args.pak or mod.pak, args.previous)
    mod.work.mkdir(parents=True, exist_ok=True)
    output = mod.work / 'Cosmetic.json'
    output.write_text(json_text(dict(report, id=mod.name)), encoding='utf-8')
    current = report['current']
    print('{}：{} 个包，{} 条风险，当前未知 {} 条，旧版未知 {} 条。'.format(
        report['status'], len(current['packages']), len(current['risks']), len(current['unknown']),
        len(report['previous']['unknown']) if report['previous'] else 0))
    if report['changes']:
        paths = report['changes']['paths']
        print('包路径：新增 {added}，移除 {removed}，改写 {changed}。'.format(**{k: len(v) for k, v in paths.items()}))
    if current['risks']:
        print('先核对入口、蓝图、碰撞和玩法依赖；能否只用网格、材质或 Morph + 动画序列曲线？')
    print(SCOPE, output)
    if args.strict and report['status'] != 'no-findings':
        raise ValueError('外观包存在风险或检查不完整：' + str(output))


def register(commands):
    parser = commands.add_parser('cosmetic-check', help='检查成品的外观替换风险与版本差异，不推断 Verified 分级')
    parser.add_argument('id')
    parser.add_argument('--pak', type=Path, help='待查 PAK，默认 dist/<ID>.pak')
    parser.add_argument('--previous', type=Path, help='同一 Mod 的旧版 PAK')
    parser.add_argument('--strict', action='store_true', help='当前存在风险或任一版检查不完整时返回非零')
    parser.set_defaults(handler=check)
