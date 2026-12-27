"""Verified edits of serialized UE 4.27 fields. Never edit code or raw byte offsets."""
import json
import math
from pathlib import Path
import struct
import tempfile

from analysis.assets import extract, stock_pak, studio
from core.engine import WORK, read_json
from core.mod import HUB_ROOTS, json_text, packages, sha256, write_recipe
from core.pak import MOUNT, OPTIONAL, REQUIRED, repak

# Only these property types have a fixed-width numeric or boolean Value.
FORMATS = {'Int': 'i', 'Int8': 'b', 'Int16': 'h', 'Int64': 'q', 'UInt16': 'H',
           'UInt32': 'I', 'UInt64': 'Q', 'Float': 'f', 'Double': 'd', 'Bool': '?'}
TYPES = {'UAssetAPI.PropertyTypes.Objects.' + k + 'PropertyData, UAssetAPI': k for k in FORMATS}
TABLE = 'UAssetAPI.ExportTypes.DataTableExport, UAssetAPI'
STRING = 'UAssetAPI.PropertyTypes.Objects.StrPropertyData, UAssetAPI'
# UAssetAPI includes the little-endian PACKAGE_FILE_TAG in BulkData even with no payload.
PACKAGE_TRAILER = 'wYMqng=='


def scalar(kind, value):
    if kind == 'Str':
        if isinstance(value, str) and '\0' not in value:
            return value
        raise ValueError('字符串必须为不含 NUL 的 JSON 字符串。')
    fmt = '<' + FORMATS[kind]
    valid = (bool,) if kind == 'Bool' else (float, int) if kind in ('Float', 'Double') else (int,)
    if type(value) in valid:
        try:
            result = struct.unpack(fmt, struct.pack(fmt, value))[0]
            if math.isfinite(result) and not (value and result == 0):
                return result
        except (OverflowError, struct.error):
            pass
    raise ValueError('{} 不能表示 {!r}'.format(kind, value))


def leaves(prop, key):
    value = prop.get('Value')
    tag = prop.get('$type')
    if isinstance(value, list) and tag == 'UAssetAPI.PropertyTypes.Objects.ArrayPropertyData, UAssetAPI':
        for i, item in enumerate(value):
            yield from leaves(item, '{}[{}]'.format(key, i))
    elif isinstance(value, list) and tag == 'UAssetAPI.PropertyTypes.Structs.StructPropertyData, UAssetAPI':
        for item in value:
            yield from leaves(item, key + '.' + item['Name'])
    else:
        yield key, prop


def table_cells(doc):
    for export in doc['Exports']:
        if export.get('$type') != TABLE:
            continue
        for row in export['Table']['Data']:
            for prop in row['Value']:
                for column, cell in leaves(prop, prop['Name']):
                    yield export['ObjectName'], row['Name'], column, cell


def cell_key(table, row, column):
    return '{}:Rows[{}].{}'.format(table, json.dumps(row, ensure_ascii=False), column)


def walk_properties(doc):
    for export in doc['Exports']:
        for prop in export.get('Data') or []:
            if isinstance(prop, dict) and 'Name' in prop:
                yield from leaves(prop, export['ObjectName'] + ':' + prop['Name'])
    for table, row, col, prop in table_cells(doc):
        yield cell_key(table, row, col), prop


def fields(doc):
    """Reject ambiguous paths even if only one of the two properties is writable."""
    found = {}
    objects = []
    seen = set()
    duplicates = set()
    for key, prop in walk_properties(doc):
        if key in seen:
            duplicates.add(key)
            continue
        seen.add(key)
        tag = prop.get('$type')
        kind = TYPES.get(tag)
        value = prop.get('Value')
        if kind:
            if kind in ('Float', 'Double') and value in ('+0', '-0'):
                value = float(value)
            if type(value) in (float, int, bool) and math.isfinite(value):
                found[key] = prop, kind, scalar(kind, value)
        elif tag == STRING and ':Rows[' in key and isinstance(value, str):
            found[key] = prop, 'Str', value
        elif tag == 'UAssetAPI.PropertyTypes.Objects.ObjectPropertyData, UAssetAPI':
            objects.append((key, prop))
    if objects:
        from packaging.redirect import references
        found.update(references(doc, objects))
    for key in duplicates:
        found.pop(key, None)
    return found


def baseline(pak, package, directory, names=None):
    if not package.startswith('/Game/'):
        raise ValueError('只允许显式 /Game/ 包。')
    relative = packages([package[6:]])[0]
    if '/' not in relative or relative.split('/')[0].lower() in HUB_ROOTS:
        raise ValueError('禁止覆盖该包：' + package)
    original = extract(pak, package, directory, names)
    hashes = {ext: sha256(original.with_suffix(ext)) for ext in REQUIRED + OPTIONAL
              if original.with_suffix(ext).is_file()}
    if not set(REQUIRED) <= hashes.keys():
        raise ValueError('需要成对的已 Cook .uasset/.uexp：' + package)
    return original, hashes


def decode(asset, raw):
    studio('json', asset, '--out', raw)
    return read_json(raw)


def apply_package(doc, edits, pak, package, names, folder):
    targets = {}
    loaded = {}

    def load(path):
        if path.casefold() == package.casefold():
            raise ValueError('不能将跨包引用指向自身：' + path)
        if path not in loaded:
            work = folder / ('target' + str(len(loaded)))
            work.mkdir()
            asset, targets[path] = baseline(pak, path, work, names)
            loaded[path] = decode(asset, work / 'asset.json')
        return loaded[path]

    apply(doc, edits, load)
    return targets


def plan(package, pak, name=None, assignments=(), redirects=(), target_pak=None):
    if target_pak and not redirects:
        raise ValueError('--target-pak 只能与 --replace 一起使用。')
    WORK.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        source = stock_pak(pak)
        names = set(repak('list', source))
        asset, hashes = baseline(source, package, Path(tmp), names)
        doc = decode(asset, asset.with_suffix('.json'))
        available = fields(doc)
        if not available:
            raise ValueError('没有唯一且可编辑的属性：' + package)
        if name is None:
            for key, (_, kind, value) in available.items():
                print('{}={}  ({})'.format(key, json.dumps(value, ensure_ascii=False), kind))
            return
        if package.split('/')[2].lower() == name.lower():
            raise ValueError('覆盖包必须位于自己的 Mod 目录之外。')
        edits = []
        for option, entries in (('--set', assignments), ('--replace', redirects)):
            for assignment in entries:
                key, sep, text = assignment.partition('=')
                if not sep or key not in available:
                    raise ValueError('请用 patch-fields 查找唯一的 导出:属性=值：' + assignment)
                _, kind, before = available[key]
                if (kind == 'Object') != (option == '--replace'):
                    raise ValueError('对象引用必须使用 --replace，其他值用 --set：' + key)
                after = text if kind == 'Object' else json.loads(text)
                edits.append({'field': key, 'type': kind, 'before': before, 'after': after})
        if target_pak:
            source = stock_pak(target_pak)
            names = set(repak('list', source))
        targets = apply_package(doc, edits, source, package, names, Path(tmp))
        patch = {'sha256': hashes, 'edits': edits}
        if targets:
            patch['targets'] = targets
        write_recipe(name, {'generator': 'patch', 'patches': {package[6:]: patch}}, pak, target_pak)


def apply(doc, edits, load=None):
    if not isinstance(edits, list) or not edits:
        raise ValueError('edits 必须是非空数组。')
    available = fields(doc)
    seen = set()
    for edit in edits:
        if not isinstance(edit, dict) or edit.keys() != {'field', 'type', 'before', 'after'}:
            raise ValueError('每项修改必须指定 field、type、before 和 after。')
        key = edit['field']
        if not isinstance(key, str) or key not in available or key in seen:
            raise ValueError('属性缺失、不支持或重复：' + str(key))
        seen.add(key)
        prop, kind, value = available[key]
        if kind == 'Object':
            if not load or edit['type'] != kind or value != edit['before'] or not isinstance(edit['after'], str):
                raise ValueError('引用类型或原始路径不匹配：' + key)
            from packaging.redirect import redirect
            redirect(doc, prop, edit['after'], load)
            continue
        if edit['type'] != kind or scalar(kind, edit['before']) != value:
            raise ValueError('类型或原值不匹配：' + key)
        after = scalar(kind, edit['after'])
        if after == value:
            raise ValueError('修改前后值相同：' + key)
        prop['Value'] = after


def patch_packages(mod, base, source, target_pak):
    pak = stock_pak(source)
    target = stock_pak(target_pak) if target_pak else pak
    for path in {pak, target}:
        if path == mod.pak.resolve() or (mod.pak.exists() and path.samefile(mod.pak)):
            raise ValueError('输入 PAK 不能是当前发布目标。')
    names = set(repak('list', pak))
    target_names = names if target == pak else set(repak('list', target))
    cooked = base / 'patched'
    for package, spec in mod.data['patches'].items():
        if not isinstance(spec, dict) or spec.keys() - {'sha256', 'edits', 'targets'} or not {'sha256', 'edits'} <= spec.keys():
            raise ValueError('每个覆盖项必须指定 sha256 和 edits：' + package)
        folder = (cooked / MOUNT / package).parent
        folder.mkdir(parents=True, exist_ok=True)
        asset, hashes = baseline(pak, '/Game/' + package, folder, names)
        if hashes != spec['sha256']:
            raise ValueError('源包指纹不符，需重新核对版本和属性：' + package)
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            raw = Path(tmp) / 'asset.json'
            result = Path(tmp) / asset.name
            doc = decode(asset, raw)
            # Reject lossy serializers before accepting any intentional differences.
            studio('json', raw, '--out', result)
            if any(sha256(result.with_suffix(ext)) != hashes[ext] for ext in REQUIRED):
                raise ValueError('未修改的包无法逐字节往返：' + package)
            targets = apply_package(doc, spec['edits'], target, '/Game/' + package, target_names, Path(tmp))
            if targets != spec.get('targets', {}):
                raise ValueError('替换目标指纹变化或缺失：' + package)
            raw.write_text(json_text(doc), encoding='utf-8')
            studio('json', raw, '--out', result)
            exported = result.with_suffix('.uexp')
            header_changed = sha256(result) != hashes['.uasset']
            if not header_changed and sha256(exported) == hashes['.uexp']:
                raise ValueError('未产生修改：' + package)
            if header_changed:
                # Only name/import growth, or a single DataTable's variable-length strings.
                if set(hashes) - set(REQUIRED) or doc.get('BulkData') not in (None, '', PACKAGE_TRAILER):
                    raise ValueError('不支持移动包含 bulk 的包头：' + package)
                shift = result.stat().st_size - asset.stat().st_size
                delta = exported.stat().st_size - asset.with_suffix('.uexp').stat().st_size
                if delta:
                    if (len(doc['Exports']) != 1 or doc['Exports'][0]['$type'] != TABLE
                            or not any(e['type'] == 'Str' for e in spec['edits'])):
                        raise ValueError('导出长度出现意外变化：' + package)
                    doc['Exports'][0]['SerialSize'] += delta
                if not targets and (shift or not delta):
                    raise ValueError('意外的包头变化：' + package)
                for export in doc['Exports']:
                    export['SerialOffset'] += shift
            # UAssetStudio represents signed floating zero as a string on readback.
            actual = decode(result, raw.with_name('readback.json'))
            current = fields(actual)
            for edit in spec['edits']:
                prop, kind, value = current[edit['field']]
                if kind == 'Object':
                    if value != edit['after']:
                        raise ValueError('回读的对象路径不符：' + edit['field'])
                else:
                    prop['Value'] = value
                print('{} {}: {} → {}'.format(package, edit['field'], edit['before'], value))
            if actual != doc:
                raise ValueError('整包回读与计划不符：' + package)
            if header_changed:
                result.replace(asset)
            exported.replace(asset.with_suffix('.uexp'))
    if target_pak:
        if not any(p.get('targets') for p in mod.data['patches'].values()):
            raise ValueError('--target-pak 仅用于包含引用替换的清单。')
        print('替换目标未嵌入，运行时请同时启用：' + str(target))
    return cooked
