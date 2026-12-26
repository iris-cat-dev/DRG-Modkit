"""Read-only ABI and discovery checks for the community Mod Hub in a local PAK."""
from pathlib import Path
import subprocess
import tempfile

from analysis.assets import expressions, extract, stock_pak, studio
from core.engine import read_json

HOST = '/Game/ModHub/Mod_ModHub'
MOD = '/Game/_ModHub/IHubMod'
PAGE = '/Game/_ModHub/IHubPageWidget'
MOD_CLASS = MOD + '.IHubMod_C'
PAGE_CLASS = PAGE + '.IHubPageWidget_C'
DISCOVERY = '/Script/Engine.GameplayStatics.GetAllActorsWithInterface'
ABI = {
    MOD: {
        'GetModInfo': [('ModName', 'Text'), ('ModAuthor', 'Text'), ('ModVersion', 'Text')],
        'GetModPages': [('HubPages', 'Interface<{}>[]'.format(PAGE_CLASS))],
    },
    PAGE: {
        'GetPageInfo': [('PageName', 'Text')],
        'GetContainerMode': [('bStretchToContainer', 'Bool')],
    },
}


def _import(doc, index, kind='Class'):
    # These references must be imports, not same-named exports in the inspected package.
    parts = []
    imports = doc['Imports']
    chain = ('Function', 'Class', 'Package') if kind == 'Function' else (kind, 'Package')
    for expected in chain:
        if not -len(imports) <= index < 0:
            raise ValueError('无效的导入链，索引：{}'.format(index))
        row = imports[-index - 1]
        if row['ClassName'] != expected:
            raise ValueError('导入 {} 应为 {}，实际为 {}'.format(row['ObjectName'], expected, row['ClassName']))
        parts.append(row['ObjectName'])
        index = row['OuterIndex']
    if index:
        raise ValueError('导入包不是根对象：' + parts[-1])
    return '.'.join(reversed(parts))


def _blueprint(doc, package):
    name = package.rsplit('/', 1)[1] + '_C'
    matches = [(i, obj) for i, obj in enumerate(doc['Exports'], 1)
               if obj['ObjectName'] == name and not obj['OuterIndex'] and obj['bIsAsset']]
    if len(matches) != 1:
        raise ValueError('缺少唯一的顶层蓝图类 ' + name)
    owner, cls = matches[0]
    flags = cls.get('ClassFlags', '').split(', ')
    interface = package in ABI
    widget = package.endswith('/WBP_HubSettings')
    parent = '/Script/CoreUObject.Interface' if interface else '/Script/Engine.Actor'
    if widget:
        parent = '/Script/UMG.UserWidget'
    kind = '/Script/UMG.WidgetBlueprintGeneratedClass' if widget else '/Script/Engine.BlueprintGeneratedClass'
    if (_import(doc, cls['ClassIndex']) != kind
            or 'CLASS_CompiledFromBlueprint' not in flags or ('CLASS_Interface' in flags) != interface
            or _import(doc, cls['SuperIndex']) != parent or cls.get('SuperStruct') != cls['SuperIndex']):
        raise ValueError('{} 不是预期的 {}（父类 {}）'.format(name, kind, parent))
    functions = {}
    for key, index in cls['FuncMap']:
        if not 1 <= index <= len(doc['Exports']) or key in functions:
            raise ValueError('函数映射无效：' + key)
        fn = doc['Exports'][index - 1]
        if (fn['ObjectName'] != key or fn['OuterIndex'] != owner
                or _import(doc, fn['ClassIndex']) != '/Script/CoreUObject.Function'):
            raise ValueError('函数导出与所属蓝图不匹配：' + key)
        functions[key] = fn
    return cls, functions


def _signature(doc, fn, name):
    flags = set(fn['FunctionFlags'].split(', '))
    if not {'FUNC_BlueprintCallable', 'FUNC_BlueprintEvent', 'FUNC_HasOutParms'} <= flags:
        raise ValueError(name + ' 不是带输出的可调用蓝图接口函数')
    result = []
    for prop in fn['LoadedProperties']:
        # Concrete implementations also serialize their temporary registers here.
        property_flags = set(prop['PropertyFlags'].split(', '))
        if 'CPF_Parm' not in property_flags:
            continue
        if property_flags != {'CPF_Parm', 'CPF_OutParm'}:
            raise ValueError('{}.{} 应为纯输出，实际标记：{}'.format(name, prop['Name'], prop['PropertyFlags']))
        kind = prop['SerializedType']
        if kind == 'ArrayProperty':
            inner = prop['Inner']
            kind = inner['SerializedType'] + '[]'
            if inner['SerializedType'] == 'InterfaceProperty':
                target = _import(doc, inner['InterfaceClass'], 'BlueprintGeneratedClass')
                kind = 'Interface<{}>[]'.format(target)
        elif kind in ('TextProperty', 'BoolProperty'):
            kind = kind[:-len('Property')]
        result.append((prop['Name'], kind))
    return result


def _check_abi(doc, package, functions, report=False):
    for name, expected in ABI[package].items():
        if name not in functions:
            raise ValueError('接口缺少函数 ' + name)
        actual = _signature(doc, functions[name], name)
        if actual != expected:
            raise ValueError('{} 输出不匹配：预期 {}，实际 {}'.format(name, expected, actual))
        if report:
            print('蓝图接口 {}.{} 输出：{}'.format(package, name, ', '.join('{}: {}'.format(*p) for p in actual)))


def check_implementation(doc, package):
    api = PAGE if package.endswith('/WBP_HubSettings') else MOD
    cls, functions = _blueprint(doc, package)
    expected = PAGE_CLASS if api == PAGE else MOD_CLASS
    if not any(item['bImplementedByK2'] and _import(doc, item['Class'], 'BlueprintGeneratedClass') == expected
               for item in cls['Interfaces']):
        raise ValueError('{} 未实现 {}'.format(package, expected))
    _check_abi(doc, api, functions)


def _op(expr):
    return expr.get('$type', '').split(',')[0].rsplit('.', 1)[-1]


def _metadata(fn):
    # Only report literal text written directly to a named output of GetModInfo.
    values = {}
    for stmt in fn.get('ScriptBytecode') or []:
        var = stmt.get('Variable') or {}
        expr = stmt.get('Expression') or {}
        if _op(stmt) != 'EX_Let' or _op(var) != 'EX_LocalOutVariable' or _op(expr) != 'EX_TextConst':
            continue
        path = var['Variable']['New']['Path']
        text = expr['Value']
        literal = text.get('LocalizedSource') or text.get('InvariantLiteralString') or text.get('LiteralString')
        if len(path) == 1 and literal and _op(literal) in ('EX_StringConst', 'EX_UnicodeStringConst'):
            values[path[0]] = literal['Value']
    return values


def _check_host(doc, cls, functions):
    implemented = {_import(doc, item['Class'], 'BlueprintGeneratedClass')
                   for item in cls['Interfaces'] if item['bImplementedByK2']}
    if not {'/Game/_ModHub/IHub.IHub_C', MOD_CLASS} <= implemented:
        raise ValueError('宿主 Actor 未同时实现社区 IHub 与 IHubMod 接口')
    script = functions.get('SearchForMods', {}).get('ScriptBytecode')
    if not script:
        raise ValueError('宿主缺少 SearchForMods 或无法解码该函数')
    for call in expressions(script):
        if _op(call) not in ('EX_CallMath', 'EX_FinalFunction') or call['StackNode'] >= 0:
            continue
        if _import(doc, call['StackNode'], 'Function') != DISCOVERY:
            continue
        args = call['Parameters']
        if (len(args) == 3 and _op(args[1]) == 'EX_ObjectConst'
                and _import(doc, args[1]['Value'], 'BlueprintGeneratedClass') == MOD_CLASS):
            break
    else:
        raise ValueError('SearchForMods 未调用 {} 发现 {}'.format(DISCOVERY, MOD_CLASS))
    info = _metadata(functions.get('GetModInfo', {}))
    for key, expected in [('ModName', 'Mod Hub'), ('ModAuthor', 'GoldBl4d3')]:
        if key in info and info[key] != expected:
            raise ValueError('宿主 GetModInfo 的 {} 与社区 Mod Hub 不符：{}'.format(key, info[key]))
    print('宿主 {}.SearchForMods → {}({})'.format(HOST, DISCOVERY, MOD_CLASS))
    print('GetModInfo：作者 {}，版本 {}'.format(info.get('ModAuthor', '未知'), info.get('ModVersion', '未知')))


def check_hub(pak):
    if not pak or not Path(pak).is_file():
        raise ValueError('请显式指定包含社区 Mod Hub 的本地 PAK 文件。')
    package = pak
    try:
        pak = stock_pak(pak)
        with tempfile.TemporaryDirectory(prefix='drg-hub-') as folder:
            for package in (HOST, MOD, PAGE):
                source = extract(pak, package, Path(folder))
                raw = source.with_suffix('.json')
                studio('json', source, '--out', raw)
                doc = read_json(raw)
                cls, functions = _blueprint(doc, package)
                if package == HOST:
                    _check_host(doc, cls, functions)
                else:
                    _check_abi(doc, package, functions, report=True)
    except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError('Mod Hub 检查失败：{}：{}'.format(package, error)) from error
    print('社区 Mod Hub 宿主发现逻辑与四个接口签名核验通过：', pak)
