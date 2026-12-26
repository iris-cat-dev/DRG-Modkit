"""Read-only inspection of locally available UE 4.27 packages, never load them in the editor."""
from collections import Counter
import os
from pathlib import Path
import re
import subprocess
import tempfile

from engine import REPAK, ROOT, WORK, commandlet, read_json
from mod import json_text, packages, sha256
from pack import OPTIONAL, repak


def stock_pak(explicit):
    path = explicit or os.environ.get('DRG_STOCK_PAK')
    if path:
        return Path(path).resolve(strict=True)
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as key:
                steam = Path(winreg.QueryValueEx(key, 'SteamPath')[0])
            vdf = (steam / 'steamapps/libraryfolders.vdf').read_text(encoding='utf-8-sig')
            for root in [steam] + [Path(s) for s in re.findall(r'"path"\s+"([^"]+)"', vdf)]:
                pak = root / 'steamapps/common/Deep Rock Galactic/FSD/Content/Paks/FSD-WindowsNoEditor.pak'
                if pak.is_file():
                    return pak
        except OSError:
            pass
    raise ValueError('请通过 --pak 或 DRG_STOCK_PAK 指定有权使用的本地 PAK。')


MOUNTS = {'/Game/': 'FSD/Content/', '/Engine/': 'Engine/Content/'}


def package_file(path):
    for prefix, mount in MOUNTS.items():
        if path.startswith(prefix):
            relative = path[len(prefix):]
            packages([relative])
            return mount + relative
    raise ValueError('请使用 /Game/ 或 /Engine/ 开头的包名，不带扩展名。')


def catalog(query, pak):
    pak = stock_pak(pak)
    hits = []
    for file in repak('list', pak):
        if not file.endswith(('.uasset', '.umap')):
            continue
        for prefix, mount in MOUNTS.items():
            if file.startswith(mount):
                path = prefix + file[len(mount):].rsplit('.', 1)[0]
                if query.casefold() in path.casefold():
                    hits.append(path)
                break
    folder = WORK / 'Catalog'
    folder.mkdir(parents=True, exist_ok=True)
    report = folder / (pak.stem + '.json')
    report.write_text(json_text({'source': str(pak), 'query': query, 'packages': hits}), encoding='utf-8')
    for path in hits[:50]:
        print(path)
    print('{} 个匹配，完整清单：{}'.format(len(hits), report))


def inspect_asset(path):
    package_file(path)
    out = WORK / 'Inspect' / (path[1:] + '.json')
    out.parent.mkdir(parents=True, exist_ok=True)
    commandlet('DRGInspect', out.with_suffix('.log'), '-nullrhi', '-Asset=' + path,
               '-Output=' + out.as_posix(), marker='DRG_INSPECT_OK')
    data = read_json(out)
    if data['path'] != path:
        raise ValueError('报告包路径与请求不一致。')
    print(data['class'], out)


def declaration_from_pak(package, pak):
    """Use exactly the top-level export; never infer a type from a filename."""
    package_file(package)
    with tempfile.TemporaryDirectory(dir=WORK) as temp:
        folder = Path(temp)
        file = extract(stock_pak(pak), package, folder)
        raw = folder / 'asset.json'
        studio('json', file, '--out', raw)
        doc = read_json(raw)
    rows = [row for row in summarize(doc)['exports']
            if not row['outer'] and doc['Exports'][row['index'] - 1].get('bIsAsset')]
    if len(rows) != 1:
        raise ValueError('无法唯一确定主资产，请先用 analyze 核对导出表。')
    item = rows[0]
    leaf = package.split('/')[-1]
    if item['name'] == leaf + '_C' and item['class'] == '/Script/Engine.BlueprintGeneratedClass':
        field, target = 'parent', item.get('parent', '')
    elif item['name'] == leaf:
        field, target = 'class', item['class']
    else:
        raise ValueError('主导出不是同名普通对象或普通蓝图生成类，不能自动声明。')
    if not re.fullmatch(r'/Script/(?:Engine|FSD)\.\w+', target):
        raise ValueError('需要可解析的直接原生类，不能跳过中间父类：' + target)
    spec = WORK / 'Declarations' / (package[6:] + '.json')
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text(json_text({'assets': [{'path': package, field: target}]}), encoding='utf-8')
    print('{} {} → {}'.format(field, target, spec), flush=True)
    return spec


def virtual(spec, verify_only, pak):
    if spec.startswith('/Game/'):
        spec = declaration_from_pak(spec, pak)
    elif pak:
        raise ValueError('--pak 只适用于 /Game/ 包名。')
    else:
        spec = Path(spec).resolve(strict=True)
    args = ['-nullrhi', '-Spec=' + spec.as_posix()]
    if not verify_only:
        commandlet('DRGVirtual', WORK / 'Virtual.log', *args, marker='DRG_VIRTUAL_OK')
    commandlet('DRGVirtual', WORK / 'VirtualVerify.log', *args, '-Verify', marker='DRG_VIRTUAL_VERIFY_OK')
    print('虚拟资产已在独立进程核验。仅作声明，不可发布：', spec)


def extract(pak, package, folder):
    stem = package_file(package)
    names = set(repak('list', pak))
    main = next((ext for ext in ('.uasset', '.umap') if stem + ext in names), None)
    if not main:
        raise ValueError('PAK 内找不到 {}，先用 catalog 核对路径和大小写。'.format(stem))
    base = folder / Path(stem).name
    for ext in (main, '.uexp') + OPTIONAL:
        if stem + ext not in names:
            continue
        with base.with_suffix(ext).open('wb') as stream:
            subprocess.run([str(REPAK), 'get', str(pak), stem + ext], stdout=stream, check=True)
    return base.with_suffix(main)


def studio(action, source, *flags):
    cli = os.environ.get('DRG_UAS') or str(ROOT / 'Tools/UAssetStudio.Cli.exe')
    result = subprocess.run([cli, action, str(source), '--ue-version', 'VER_UE4_27', *map(str, flags)],
                            capture_output=True, encoding='utf-8', errors='replace')
    # Some UAS builds report exceptions on stderr with a successful exit code.
    if result.returncode or result.stderr.strip():
        raise RuntimeError('UAssetStudio {}: {}'.format(action, result.stderr or result.stdout))


def expressions(value):
    if isinstance(value, list):
        for child in value:
            yield from expressions(child)
    elif isinstance(value, dict):
        if '.EX_' in value.get('$type', ''):
            yield value
        for child in value.values():
            yield from expressions(child)


def summarize(doc):
    imports, exports = doc['Imports'], doc['Exports']

    def resolve(index):
        parts, seen = [], set()
        while index:
            if index in seen or not -len(imports) <= index <= len(exports):
                raise ValueError('包的 OuterIndex 无效：' + str(index))
            seen.add(index)
            obj = imports[-index - 1] if index < 0 else exports[index - 1]
            parts.append(obj['ObjectName'])
            index = obj['OuterIndex']
        return '.'.join(reversed(parts))

    def value(prop, depth=0):
        # Preserve named struct members and array order while leaving large payloads in the raw dump.
        if not isinstance(prop, dict) or 'Value' not in prop:
            return prop
        raw = prop['Value']
        kind = prop.get('$type', '')
        if '.ObjectPropertyData,' in kind and isinstance(raw, int):
            return resolve(raw) or None
        if isinstance(raw, list):
            if depth >= 6 or len(raw) > 128:
                return {'items': len(raw), 'detail': 'asset.json'}
            if '.StructPropertyData,' in kind and all(isinstance(x, dict) and 'Name' in x for x in raw):
                return {x['Name']: value(x, depth + 1) for x in raw}
            return [value(x, depth + 1) for x in raw]
        return raw

    summary = {'dependencies': sorted({x['ObjectName'] for x in imports if x['ClassName'] == 'Package'}),
               'exports': [], 'functions': [], 'models': [], 'materials': [], 'effects': []}
    for i, obj in enumerate(exports, 1):
        cls = resolve(obj['ClassIndex'])
        name = obj['ObjectName']
        kind = cls.rsplit('.', 1)[-1]
        props = {p['Name']: p for p in obj.get('Data') or [] if 'Name' in p}
        row = {'index': i, 'name': name, 'class': cls, 'outer': resolve(obj['OuterIndex']),
               'fields': list(props)}
        summary['exports'].append(row)
        if obj.get('SuperIndex'):
            row['parent'] = resolve(obj['SuperIndex'])
        if 'FunctionExport' in obj.get('$type', ''):
            calls, ops = [], Counter()
            for expr in expressions(obj.get('ScriptBytecode')):
                op = expr['$type'].split(',')[0].rsplit('.', 1)[-1]
                ops[op] += 1
                if 'StackNode' in expr:
                    calls.append(resolve(expr['StackNode']))
                elif 'VirtualFunctionName' in expr:
                    calls.append(expr['VirtualFunctionName'])
            summary['functions'].append({'name': name, 'calls': calls, 'opcodes': ops,
                                         'decoded': isinstance(obj.get('ScriptBytecode'), list)})
        if kind in ('StaticMesh', 'SkeletalMesh', 'Skeleton', 'PhysicsAsset'):
            refs = [resolve(-n) for n, imp in enumerate(imports, 1) if imp['ClassName'] in (
                'Skeleton', 'PhysicsAsset', 'Material', 'MaterialInstanceConstant', 'MaterialInstance')]
            summary['models'].append({'name': name, 'kind': kind, 'importedResources': refs,
                                      'fields': {k: value(v) for k, v in props.items() if k in (
                                          'Skeleton', 'PhysicsAsset', 'LODInfo', 'StaticMaterials', 'Sockets', 'bHasVertexColors')}})
        if kind.startswith('Material'):
            summary['materials'].append({'name': name, 'kind': kind, 'fields': {
                k: value(v) for k, v in props.items() if 'Parameter' in k or k in (
                    'Parent', 'BlendMode', 'TwoSided', 'ShadingModel', 'BasePropertyOverrides', 'ReferencedTextures')}})
        if kind.startswith(('Particle', 'Niagara', 'Distribution')):
            summary['effects'].append({'name': name, 'kind': kind, 'outer': row['outer'],
                                       'fields': {k: value(v) for k, v in props.items() if k not in ('ScriptData', 'CachedScriptVM')}})
    return summary


def analyze(source, pak, kms):
    loose = not source.startswith(tuple(MOUNTS))
    if loose:
        file = Path(source).resolve(strict=True)
        if pak or file.suffix.lower() not in ('.uasset', '.umap'):
            raise ValueError('散文件应为 .uasset 或 .umap，不能同时传 --pak。')
        key = 'Loose/' + file.stem
    else:
        package_file(source)
        pak = stock_pak(pak)
        key = pak.stem + '/' + source[1:]
    output = WORK / 'Cooked' / key
    output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        temp = Path(tmp)
        if not loose:
            file = extract(pak, source, temp)
        raw = temp / 'asset.json'
        studio('json', file, '--out', raw)
        report = summarize(read_json(raw))
        report['source'] = str(file) if loose else {'pak': str(pak), 'package': source}
        report['sha256'] = {p.name: sha256(p) for p in [file, file.with_suffix('.uexp')] if p.is_file()}
        if kms:
            studio('decompile', file, '--outdir', temp)
            script = next(temp.glob('*.kms'), None)
            if not script or not script.stat().st_size:
                raise ValueError('未生成 KMS，请检查是否有可解码的蓝图函数。')
            script.replace(output / 'blueprint.kms')
        elif (output / 'blueprint.kms').exists():
            (output / 'blueprint.kms').unlink()
        raw.replace(output / raw.name)
        (output / 'summary.json').write_text(json_text(report), encoding='utf-8')
    print(' '.join('{}={}'.format(k, len(report[k])) for k in ('exports', 'functions', 'models', 'materials', 'effects')))
    print(output / 'summary.json')
