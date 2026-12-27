"""Retarget individual UE 4.27 hard object properties without renumbering existing imports."""
import re

from core.mod import packages

OBJECT = 'UAssetAPI.PropertyTypes.Objects.ObjectPropertyData, UAssetAPI'
CORE = '/Script/CoreUObject'
PRELOAD = ('SerializationBeforeSerializationDependencies', 'CreateBeforeSerializationDependencies',
           'SerializationBeforeCreateDependencies', 'CreateBeforeCreateDependencies')


def _import(doc, index):
    imports = doc['Imports']
    if type(index) is int and -len(imports) <= index < 0:
        row = imports[-index - 1]
        if not row.get('bImportOptional') and not row.get('PackageName'):
            return row
    return {}


def _package(doc, index):
    row = _import(doc, index)
    if (row.get('ClassPackage') == CORE and row['ClassName'] == 'Package'
            and row['OuterIndex'] == 0):
        return row
    return {}


def _source(doc, prop):
    if prop.get('$type') != OBJECT:
        return None
    row = _import(doc, prop.get('Value'))
    if not row:
        return None
    module, kind = row['ClassPackage'], row['ClassName']
    # Blueprint classes, CDOs, script fields and subobjects are not asset parameters.
    if (not module.startswith('/Script/') or module == CORE or 'Blueprint' in kind
            or kind in ('Class', 'Function', 'UserDefinedEnum', 'UserDefinedStruct', 'World')
            or kind.endswith('GeneratedClass') or row['ObjectName'].startswith('Default__')):
        return None
    outer = _package(doc, row['OuterIndex'])
    path = outer.get('ObjectName', '')
    if path.startswith('/Game/') and path.rsplit('/', 1)[1] == row['ObjectName']:
        return outer, row
    return None


def references(doc, items=None):
    """Use the same field paths and ambiguity rule as scalar patches."""
    if items is None:
        from packaging.patch import walk_properties
        items = walk_properties(doc)
    found = {}
    for key, prop in items:
        source = _source(doc, prop)
        if key in found or not source:
            found[key] = None
        else:
            outer, row = source
            found[key] = prop, 'Object', outer['ObjectName'] + '.' + row['ObjectName']
    return {k: v for k, v in found.items() if v is not None}


def _check_target(doc, name, source):
    matches = [e for e in doc['Exports'] if e['OuterIndex'] == 0 and e['ObjectName'] == name]
    if (len(matches) != 1 or not matches[0].get('bIsAsset')
            or 'RF_Public' not in matches[0].get('ObjectFlags', '').split(', ')):
        raise ValueError('找不到唯一的公开顶层目标资产：' + name)
    cls = _import(doc, matches[0]['ClassIndex'])
    if (cls.get('ClassPackage') != CORE or cls['ClassName'] != 'Class'
            or cls['ObjectName'] != source['ClassName']
            or _package(doc, cls['OuterIndex']).get('ObjectName') != source['ClassPackage']):
        raise ValueError('目标 {} 必须是 {}.{}，不接受子类或重定向器。'.format(
            name, source['ClassPackage'], source['ClassName']))


def _fname_base(name):
    # UAssetAPI FName.FromString splits Foo_2 into (Foo, 3), but preserves Foo_02 verbatim.
    stem, _, suffix = name.rpartition('_')
    if stem and re.fullmatch(r'0|[1-9][0-9]{0,9}', suffix) and int(suffix) < 2147483647:
        return stem
    return name


def _target_index(doc, source, package, name):
    imports, extra = doc['Imports'], []

    def ensure(template, outer, text):
        hits = [(-i, row) for i, row in enumerate(imports, 1)
                if row['OuterIndex'] == outer and row['ObjectName'].casefold() == text.casefold()]
        if hits:
            index, row = hits[0]
            if (len(hits) != 1 or row['ObjectName'] != text or not _import(doc, index)
                    or row['ClassName'] != template['ClassName']
                    or row['ClassPackage'] != template['ClassPackage']):
                raise ValueError('已有导入的大小写、类型或唯一性不符：' + text)
            return index
        extra.append(dict(template, ObjectName=text, OuterIndex=outer))
        return -(len(imports) + len(extra))

    outer, row = source
    package_index = ensure(outer, 0, package)
    index = ensure(row, package_index, name)
    if extra:
        names = doc['NameMap']
        for item in extra:
            base = _fname_base(item['ObjectName'])
            if base not in names:
                names.append(base)
        for generation in doc['Generations']:
            generation['NameCount'] = len(names)
        doc['NamesReferencedFromExportDataCount'] = len(names)
        imports.extend(extra)
    return index


def _dependencies(doc, owner, old, new):
    # UE4 strips DependsMap rows when cooking and stores preload edges on each export.
    # Never drop old edges: native payloads or another property can still need them.
    if doc.get('DependsMap'):
        indices = doc['DependsMap'][owner]
        if old in indices and new not in indices:
            indices.append(new)
    if doc.get('UsesEventDrivenLoader'):
        export = doc['Exports'][owner]
        edges = [export[key] for key in PRELOAD]
        required = [edge for edge in edges if old in edge] or [export['CreateBeforeSerializationDependencies']]
        for edge in required:
            if new in edge or new in export['SerializationBeforeCreateDependencies']:
                continue
            if edge is export['CreateBeforeSerializationDependencies'] and any(new in e for e in edges):
                continue
            edge.append(new)


def redirect(doc, prop, target, load):
    """Resolve the exact public target from the source PAK even when already imported."""
    from packaging.patch import walk_properties
    source = _source(doc, prop)
    if not source:
        raise ValueError('只能替换指向 /Game/ 顶层普通资产的硬引用。')
    if not isinstance(target, str) or not target.startswith('/Game/'):
        raise ValueError('目标必须使用完整对象路径 /Game/.../A.A。')
    package, _, name = target.partition('.')
    packages([package[6:]])
    if name != package.rsplit('/', 1)[1]:
        raise ValueError('目标对象必须与包同名：' + target)
    if package.casefold() == source[0]['ObjectName'].casefold():
        raise ValueError('修改前后引用相同：' + target)
    owner = next((i for i, export in enumerate(doc['Exports'])
                  if any(p is prop for _, p in walk_properties({'Exports': [export]}))), None)
    if owner is None:
        raise ValueError('找不到该硬引用所属的导出对象。')
    _check_target(load(package), name, source[1])
    index = _target_index(doc, source, package, name)
    _dependencies(doc, owner, prop['Value'], index)
    prop['Value'] = index
