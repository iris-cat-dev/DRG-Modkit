"""Compare actual repak payloads. Decode only the affected UE packages, in isolation."""
import hashlib
import json
from pathlib import Path
import re
import tempfile

from analysis.assets import MOUNTS, extract, package_file, studio, summarize
from core.engine import read_json
from core.mod import DEVICE, sha256
from core.pak import OPTIONAL, REQUIRED, repak
from packaging.patch import leaves


# Check compound bulk suffixes first. A package allow-list entry covers its sidecars only.
SUFFIXES = sorted(REQUIRED + OPTIONAL + ('.umap',), key=len, reverse=True)


def check_entry(name):
    if (not name or '\ufffd' in name or re.search(r'[\\:*?"<>|\x00-\x1f\x7f]', name)
            or any(not part or part.endswith((' ', '.')) or DEVICE.fullmatch(part.split('.')[0])
                   for part in name.split('/'))):
        raise ValueError('不安全或不可辨认的 PAK 条目：' + repr(name))


def package_name(name):
    for prefix, mount in MOUNTS.items():
        if name.startswith(mount):
            for ext in SUFFIXES:
                if name.endswith(ext):
                    return prefix + name[len(mount):-len(ext)]
    return None


def scope(values):
    for value in values:
        if value.startswith('/'):
            package_file(value)
        else:
            check_entry(value)
    return sorted(set(values))


class Snapshot:
    def __init__(self, path):
        self.path = path
        self.stat = path.stat()
        info = repak('info', path)
        mount = next((s[len('mount point: '):] for s in info if s.startswith('mount point: ')), '')
        if not mount.startswith('../../../'):
            raise ValueError('不是支持的 DRG PAK 挂载点：' + repr(mount))
        if mount != '../../../':
            check_entry(mount[9:].rstrip('/'))
        names = repak('list', path)
        if not names or len({s.casefold() for s in names}) != len(names):
            raise ValueError('PAK 为空或条目重名：' + str(path))
        self.packages = {}
        for name in names:
            check_entry(name)
            package = package_name(name)
            if package:
                self.packages.setdefault(package, []).append(name)
        self.entries = {}
        for row in repak('hash-list', path):
            digest, _, name = row.partition(' ')
            if not re.fullmatch('[0-9a-f]{64}', digest) or name in self.entries:
                raise ValueError('条目散列无效或重复：' + str(path))
            self.entries[name] = digest
        if set(names) != self.entries.keys():
            raise ValueError('条目清单与实际数据不符：' + str(path))
        self.source = {'path': str(path), 'sha256': sha256(path), 'mount': mount, 'entries': len(names)}
        self.check_unchanged()

    def check_unchanged(self):
        current = self.path.stat()
        if (current.st_size, current.st_mtime_ns) != (self.stat.st_size, self.stat.st_mtime_ns):
            raise ValueError('分析过程中 PAK 已变化：' + str(self.path))

    def details(self, package):
        if package not in self.packages:
            return {}
        stem = package_file(package)
        if sum(stem + ext in self.entries for ext in ('.uasset', '.umap')) != 1:
            raise ValueError('找不到唯一的包头：' + package)
        with tempfile.TemporaryDirectory(prefix='DRGDiff-') as tmp:
            folder = Path(tmp)
            asset = extract(self.path, package, folder, self.entries)
            for name in self.packages[package]:
                if sha256(folder / Path(name).name) != self.entries[name]:
                    raise ValueError('提取内容与散列不符：' + name)
            raw = folder / 'asset.json'
            studio('json', asset, '--out', raw)
            try:
                return describe(read_json(raw))
            except (KeyError, AttributeError, TypeError, StopIteration, IndexError, ValueError) as error:
                raise ValueError('{} 无法解析 {}：{}'.format(self.path, package, error)) from error


def fingerprint(data):
    if data is None:
        return None
    payload = json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')
    return hashlib.sha256(payload).hexdigest()


def reference(doc, index):
    names = []
    seen = set()
    while index:
        if (type(index) is not int or index in seen
                or not -len(doc['Imports']) <= index <= len(doc['Exports'])):
            raise ValueError('无效的对象引用：' + repr(index))
        seen.add(index)
        obj = doc['Exports'][index - 1] if index > 0 else doc['Imports'][-index - 1]
        names.append(obj['ObjectName'])
        index = obj['OuterIndex']
    return '.'.join(reversed(names)) or None


def properties(doc, obj):
    fields = {}
    for prop in obj.get('Data') or []:
        # The patch walker normally omits empty containers because they have no writable leaves.
        entries = [(prop['Name'], prop)] if prop.get('Value') == [] else leaves(prop, prop['Name'])
        for key, leaf in entries:
            kind = leaf['$type'].split(',')[0].rsplit('.', 1)[-1]
            if key in fields or leaf.get('ArrayIndex'):
                key += '[{}]'.format(leaf.get('ArrayIndex', 0))
            if key in fields:
                raise ValueError('字段路径不唯一：' + key)
            value = leaf.get('Value')
            if kind == 'ObjectPropertyData':
                value = reference(doc, value)
            elif kind == 'TextPropertyData':
                # Text histories may store the actual text outside Value.
                value = {k: leaf[k] for k in ('Value', 'CultureInvariantString', 'SourceString', 'Namespace') if k in leaf}
            if isinstance(value, (dict, list, str)) and len(json.dumps(value, ensure_ascii=False)) > 1024:
                value = {'sha256': fingerprint(value)}
            fields[key] = {'type': kind, 'value': value}
    return fields


def describe(doc):
    summary = summarize(doc)
    result = {'dependencies': summary['dependencies'], 'cdo': {}, 'widgets': {}, 'functions': {}}
    functions = iter(summary['functions'])
    trees = {reference(doc, row['index']) for row in summary['exports'] if row['class'] == '/Script/UMG.WidgetTree'}
    for row, obj in zip(summary['exports'], doc['Exports']):
        path = reference(doc, row['index'])
        if 'FunctionExport' in obj.get('$type', ''):
            group = 'functions'
            data = next(functions)
            code = obj.get('ScriptBytecode') if data['decoded'] else obj.get('ScriptBytecodeRaw')
            data.update(flags=obj.get('FunctionFlags'), signatureSha256=fingerprint(obj.get('LoadedProperties')),
                        bytecodeSha256=fingerprint(code))
        else:
            if row['name'].startswith('Default__') or 'RF_ClassDefaultObject' in obj.get('ObjectFlags', ''):
                group = 'cdo'
            elif ((row['class'].startswith('/Script/UMG.') and row['class'] != '/Script/UMG.WidgetBlueprintGeneratedClass')
                  or any(path.startswith(tree + '.') for tree in trees)):
                group = 'widgets'
            else:
                continue
            data = {'class': row['class'], 'fields': properties(doc, obj)}
        if path in result[group]:
            raise ValueError('重复导出路径：' + path)
        result[group][path] = data
    return result


def delta(before, after):
    return {'added': {k: after[k] for k in sorted(after.keys() - before.keys())},
            'removed': {k: before[k] for k in sorted(before.keys() - after.keys())},
            'changed': {k: {'before': before[k], 'after': after[k]}
                        for k in sorted(before.keys() & after.keys()) if before[k] != after[k]}}


def semantic_diff(before, after):
    a, b = set(before.get('dependencies', [])), set(after.get('dependencies', []))
    report = {'dependencies': {'added': sorted(b - a), 'removed': sorted(a - b)}}
    for group in ('cdo', 'widgets', 'functions'):
        changes = delta(before.get(group, {}), after.get(group, {}))
        if group != 'functions':
            for change in changes['changed'].values():
                left, right = change['before'], change['after']
                change.update(before={'class': left['class']}, after={'class': right['class']},
                              fields=delta(left['fields'], right['fields']))
        report[group] = changes
    return report


def compare(old, new, details, allowed):
    entries = delta(old.entries, new.entries)
    touched = {name: package_name(name) for section in entries.values() for name in section}
    packages = sorted(set(touched.values()) - {None})
    unexpected = sorted(name for name, path in touched.items() if allowed and name not in allowed and path not in allowed)
    report = {'old': old.source, 'new': new.source, 'entries': entries, 'allow': allowed,
              'unexpected': unexpected, 'packages': {}}
    for package in packages:
        status = 'added' if package not in old.packages else 'removed' if package not in new.packages else 'changed'
        item = {'status': status}
        if details:
            item.update(semantic_diff(old.details(package), new.details(package)))
        report['packages'][package] = item
    old.check_unchanged()
    new.check_unchanged()
    return report
