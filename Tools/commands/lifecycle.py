"""Static lifecycle evidence, from saved K2 execution wires or Cooked 4.27 Win64 code."""
from collections import defaultdict
from pathlib import Path
import re
import subprocess
import tempfile

from analysis.assets import expressions, extract, studio, summarize
from commands.editor import inspect_asset
from core.engine import CONTENT, WORK, check_modules, engine_dir, exclusive, read_json
from core.mod import Mod, json_text, sha256
from core.pak import repak


# Actor destruction and a successful mission's end are not travel hooks.
EXITS = {'ReceiveEndPlay': 'EndPlay', 'ReceiveDestroyed': 'Destroyed', 'Destruct': 'Destruct'}
SETTLEMENT = re.compile(r'(?:Match|Mission|Game)(?:End|Complete|Fail|Result)|Debrief|Settlement', re.I)
OPERATIONS = {
    'timer': (('K2_SetTimer', 'K2_SetTimerDelegate', 'SetTimer', 'SetTimerByEvent'),
              ('K2_ClearTimer', 'K2_ClearTimerDelegate', 'K2_ClearTimerHandle', 'K2_ClearAndInvalidateTimerHandle')),
    'delegate': (('AddDelegate', 'AssignDelegate', 'AddMulticastDelegate'),
                 ('RemoveDelegate', 'ClearDelegate', 'RemoveMulticastDelegate', 'ClearMulticastDelegate')),
    'widget': (('AddToViewport', 'AddToPlayerScreen'), ('RemoveFromParent', 'RemoveFromViewport')),
    'latent': (('Delay', 'RetriggerableDelay', 'DelayUntilNextTick', 'MoveComponentTo', 'AsyncAction', 'AsyncTask'),
               ('CancelLatentActions', 'StopAnimationsAndLatentActions')),
}
ACTIONS = {name: (kind, verb) for kind, groups in OPERATIONS.items()
           for verb, names in zip(('start', 'stop'), groups) for name in names}
ACTIONS['CreateWidget'] = ('widget', 'create')


class Flow:
    def __init__(self):
        self.links = defaultdict(set)
        self.entries = {}
        self.ops = []
        self.unknown = []
        self.widget = False

    def operation(self, at, name, target):
        # Additional latent UFunctions are identified by their LatentActionInfo,
        # not by an assumed verb in the display name.
        kind, verb = ACTIONS.get(name, ('latent', 'start'))
        self.ops.append({'at': at, 'call': name, 'kind': kind, 'action': verb, 'target': target})

    def report(self):
        exits = defaultdict(list)
        reached = defaultdict(set)
        waits = {op['at'] for op in self.ops if op['kind'] == 'latent' and op['action'] == 'start'}
        for entry, start in self.entries.items():
            category = EXITS.get(entry)
            if not category and SETTLEMENT.search(entry):
                category = 'settlement'
            if not category:
                continue
            exits[category].append(entry)
            pending = [start]
            while pending:
                node = pending.pop()
                if category in reached[node]:
                    continue
                reached[node].add(category)
                if node not in waits:
                    pending.extend(self.links.get(node, ()))

        risks = []
        required = 'Destruct' if self.widget else 'EndPlay'
        for op in self.ops:
            op['fromExit'] = sorted(reached[op['at']])
            if op['action'] != 'start':
                continue
            target = op['target']
            stops = [s for s in self.ops if s['kind'] == op['kind'] and s['action'] == 'stop'
                     and target and (s['target'] == target or (s['call'].startswith('Clear') and
                                     target.startswith(s['target'] + ':')))]
            if any(required in reached[s['at']] for s in stops):
                continue
            why = '未能辨认资源或回调' if not target else '未找到同一资源的清理'
            if stops:
                via = sorted(set().union(*(reached[s['at']] for s in stops)))
                why = '清理仅见于 ' + ('、'.join(via) if via else '普通执行线或延迟之后')
            risks.append('{} {} {} @ {}：{}，需核对 {}'.format(
                op['kind'], op['call'], target or '?', op['at'], why, required))
        return {'entries': sorted(self.entries), 'exits': dict(exits), 'operations': self.ops,
                'risks': risks, 'unknown': self.unknown}


def editor_flow(doc):
    graph = Flow()
    bp = doc.get('blueprint')
    if not bp:
        return graph
    graph.widget = doc['class'].endswith('WidgetBlueprint')
    calls = []
    for page in bp['graphs']:
        nodes = page['nodes']
        by_pin = {p['id']: n for n in nodes for p in n['pins']}

        def linked(node, direction, name=None, category=None):
            for p in node['pins']:
                if p['direction'] == direction and (not category or p['type'] == category) and (not name or p['name'] == name):
                    for key in p['links']:
                        if key in by_pin:
                            yield by_pin[key]

        def source(pin=None, category=None):
            node = next(linked(n, 'in', pin, category), {})
            return node.get('variable') or node.get('function') or node.get('id', '')

        for n in nodes:
            at = n['id']
            cls = n['class'].split('K2Node_')[-1]
            name = n.get('function', '')
            graph.links[at].update(x['id'] for x in linked(n, 'out', category='exec'))
            if cls in ('Event', 'CustomEvent', 'FunctionEntry', 'ActorBoundEvent', 'ComponentBoundEvent'):
                if graph.links[at]:
                    graph.entries[name or page['name']] = at
                continue
            if cls == 'CallFunction' and not source('self'):
                calls.append((at, name))
            if cls in ('MacroInstance', 'Composite'):
                graph.unknown.append('未展开图节点 {}:{}'.format(page['name'], at))
            if name == 'Create' and 'WidgetBlueprintLibrary' in (n.get('owner') or ''):
                name = 'CreateWidget'
            if cls in ACTIONS:
                name = cls
            latent = any(p.get('typeObject') == '/Script/Engine.LatentActionInfo' for p in n['pins'])
            if (name not in ACTIONS and not latent) or not any(linked(n, 'in', category='exec')):
                continue
            kind, action = ACTIONS.get(name, ('latent', 'start'))
            if kind == 'timer':
                if action == 'start':
                    target = next((x.get('variable') for x in linked(n, 'out', 'ReturnValue') if x.get('variable')), '')
                else:
                    target = source('Handle')
                if not target:
                    target = next((p['default'] for p in n['pins'] if p['name'] == 'FunctionName' and 'default' in p), '')
                    target = target or source(category='delegate')
            elif kind == 'delegate':
                target = (source('self') or 'self') + '.' + n['delegateProperty']
                if not name.startswith('Clear'):
                    callback = source(category='delegate')
                    target = target + ':' + callback if callback else ''
                    event = next(linked(n, 'in', category='delegate'), {})
                    if action == 'start' and event and SETTLEMENT.search(n['delegateProperty']):
                        graph.entries[target] = event['id']
            elif kind == 'latent':
                target = 'self' if action == 'start' else source('self') or 'self'
            else:
                target = source('self') or 'self'
            graph.operation(at, name, target)
    for at, name in calls:
        if name in graph.entries:
            graph.links[at].add(graph.entries[name])
    return graph


# ScriptBytecodeSize, jump destinations and Ubergraph EntryPoint are VM offsets,
# NOT serialized .uexp offsets. Account for 8-byte pointers and 12-byte script names.
PAYLOAD = {
    0: 'Self Nothing True False IntZero IntOne NoObject NoInterface ComputedJump Return EndOfScript PopExecutionFlow '
       'PopExecutionFlowIfNot LetBool LetObj LetWeakObjPtr LetDelegate LetMulticastDelegate AddMulticastDelegate '
       'RemoveMulticastDelegate ClearMulticastDelegate ArrayGetByRef Tracepoint WireTracepoint Breakpoint',
    1: 'ByteConst IntConstByte PrimitiveCast SetArray',
    4: 'IntConst FloatConst Jump JumpIfNot PushExecutionFlow SkipOffsetConst Skip',
    5: 'SetMap SetSet',
    8: 'InstanceVariable LocalVariable LocalOutVariable DefaultVariable ObjectConst DynamicCast MetaCast Let '
       'LetValueOnPersistentFrame StructMemberContext ObjToInterfaceCast CrossInterfaceCast InterfaceToObjCast '
       'Int64Const UInt64Const',
    9: 'CallMath FinalFunction LocalFinalFunction CallMulticastDelegate',
    12: 'Context Context_FailSilent ClassContext NameConst BindDelegate InstanceDelegate RotationConst VectorConst',
    13: 'VirtualFunction LocalVirtualFunction StructConst ArrayConst SetConst',
    21: 'MapConst',
}
SIZE = {op: size + 1 for size, names in PAYLOAD.items() for op in names.split()}


def opcode(expr):
    return expr['$type'].split(',')[0].rsplit('EX_', 1)[-1]


def width(expr):
    name = opcode(expr)
    if name == 'StringConst':
        return 2 + len(expr['Value'])
    if name == 'UnicodeStringConst':
        return 3 + len(expr['Value'].encode('utf-16-le'))
    if name not in SIZE:
        raise ValueError('未支持的指令 EX_' + name)
    return SIZE[name]


def variable(expr):
    path = ((expr.get('Variable') or {}).get('New') or {}).get('Path', [])
    return '.'.join(path)


def cooked_flow(doc):
    graph = Flow()
    summary = summarize(doc)
    classes = [row for row in summary['exports'] if row['class'].endswith('BlueprintGeneratedClass')]
    graph.widget = any(row['class'].endswith('WidgetBlueprintGeneratedClass') for row in classes)
    functions = {row['ObjectName']: row for row in doc['Exports'] if 'FunctionExport' in row.get('$type', '')}
    if len(classes) > 1:
        graph.unknown.append('多个生成类，无法唯一归属函数')
    if len(functions) != len(summary['functions']):
        graph.unknown.append('包内存在同名函数')
    addresses = set()

    def resolve(index):
        if not index or not -len(doc['Imports']) <= index <= len(doc['Exports']):
            raise ValueError('无效函数索引 {}'.format(index))
        return (doc['Imports'][-index - 1] if index < 0 else doc['Exports'][index - 1])['ObjectName']

    for fn, row in functions.items():
        code = row.get('ScriptBytecode')
        if not isinstance(code, list):
            graph.unknown.append('字节码不可读：' + fn)
            continue
        if not code:
            continue
        offset = 0
        instructions = []
        try:
            for instruction in code:
                parts = list(expressions(instruction))
                instructions.append((offset, parts))
                offset += sum(map(width, parts))
            if offset != row['ScriptBytecodeSize']:
                raise ValueError('指令长度与 ScriptBytecodeSize 不一致')
        except ValueError as exc:
            graph.unknown.append('{}：{}'.format(fn, exc))
            # Preserve identifiable operations, but never infer reachability from bad offsets.
            instructions = [('?{}'.format(i), list(expressions(x))) for i, x in enumerate(code)]
        if not fn.startswith('ExecuteUbergraph_'):
            graph.entries[fn] = fn + ':0'
        timer_fields = {variable(inst['Expression']): variable(inst['Variable']) for inst in code
                        if opcode(inst) == 'Let' and variable(inst['Expression']) and variable(inst['Variable'])}
        callbacks = {}
        for i, (pc, parts) in enumerate(instructions):
            at = '{}:{}'.format(fn, pc)
            current = code[i]
            op = opcode(current)
            if isinstance(pc, int):
                addresses.add(at)
                if op in ('Jump', 'JumpIfNot'):
                    graph.links[at].add('{}:{}'.format(fn, current['CodeOffset']))
                elif op == 'PushExecutionFlow':
                    # A Sequence stores its continuation on the VM's flow stack.
                    graph.links[at].add('{}:{}'.format(fn, current['PushingAddress']))
                if op not in ('Jump', 'ComputedJump', 'Return', 'EndOfScript', 'PopExecutionFlow') and i + 1 < len(code):
                    graph.links[at].add('{}:{}'.format(fn, instructions[i + 1][0]))
            for part in parts:
                name = opcode(part)
                if name == 'BindDelegate':
                    callbacks[variable(part['Delegate'])] = part['FunctionName']
                if 'StackNode' in part:
                    name = resolve(part['StackNode'])
                elif 'VirtualFunctionName' in part:
                    name = part['VirtualFunctionName']
                args = part.get('Parameters', [])
                if name in functions and (part.get('StackNode', 0) > 0 or opcode(part) == 'LocalVirtualFunction'):
                    entry = args[0].get('Value') if name.startswith('ExecuteUbergraph_') and args else 0
                    graph.links[at].add('{}:{}'.format(name, entry))
                if name == 'Create' and 'StackNode' in part and part['StackNode'] < 0:
                    if resolve(doc['Imports'][-part['StackNode'] - 1]['OuterIndex']) == 'WidgetBlueprintLibrary':
                        name = 'CreateWidget'
                latent = any(opcode(arg) == 'StructConst' and resolve(arg['Struct']) == 'LatentActionInfo' for arg in args)
                if name not in ACTIONS and not latent:
                    continue
                kind, action = ACTIONS.get(name, ('latent', 'start'))
                if kind == 'timer':
                    if action == 'start':
                        local = variable(current.get('Variable', {}))
                        target = timer_fields.get(local, '')
                    elif name in ('K2_ClearTimerHandle', 'K2_ClearAndInvalidateTimerHandle'):
                        target = variable(args[-1]) if args else ''
                    else:
                        target = ''
                    if not target and name.endswith('Delegate') and args:
                        target = callbacks.get(variable(args[0]), '')
                    elif not target and name in ('K2_SetTimer', 'K2_ClearTimer') and len(args) > 1:
                        target = args[1].get('Value', '')
                elif kind == 'delegate':
                    owner = part.get('Delegate', {})
                    target = '.'.join(filter(None, (variable(owner.get('ObjectExpression', {})),
                                                    variable(owner.get('ContextExpression', owner)))))
                    if not name.startswith('Clear'):
                        delegate = part.get('DelegateToAdd') or part.get('DelegateToRemove') or {}
                        callback = callbacks.get(variable(delegate))
                        target = target + ':' + callback if callback and target else ''
                        if action == 'start' and callback and SETTLEMENT.search(target):
                            graph.entries[target] = callback + ':0'
                elif kind == 'latent':
                    target = variable(current.get('ObjectExpression', {})) if action == 'stop' else ''
                    target = target or 'self'
                else:
                    target = variable(current.get('ObjectExpression', {})) or 'self'
                graph.operation(at, name, target)
    for at, destinations in graph.links.items():
        if at in addresses and not destinations.issubset(addresses):
            graph.unknown.append('无法定位跳转目标：' + at)
    return graph


def check(args):
    mod = Mod(args.id)
    pak = args.pak.resolve(strict=True) if args.pak else None
    report = {'id': mod.name, 'source': str(pak or CONTENT), 'scope': '静态可达性；不证明业务换图或零售执行',
              'packages': []}
    if pak:
        report['sha256'] = sha256(pak)
        names = set(repak('list', pak))
    else:
        check_modules(engine_dir())
    mod.work.mkdir(parents=True, exist_ok=True)
    for relative in mod.release:
        package = '/Game/' + relative
        try:
            if pak:
                with tempfile.TemporaryDirectory(dir=mod.work) as temp:
                    file = extract(pak, package, Path(temp), names)
                    raw = Path(temp) / 'asset.json'
                    studio('json', file, '--out', raw)
                    graph = cooked_flow(read_json(raw))
            else:
                file = CONTENT / (relative + '.uasset')
                if not file.is_file():
                    raise ValueError('无编辑器源资产，请先生成或指定 --pak')
                inspect_asset(package)
                graph = editor_flow(read_json(WORK / 'Inspect' / ('Game/' + relative + '.json')))
        except (ValueError, KeyError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
            graph = Flow()
            graph.unknown.append('检查失败：' + str(error))
        item = graph.report()
        item['package'] = package
        report['packages'].append(item)
        print(package, item['exits'] or '未见退场入口', '；'.join(op['call'] for op in item['operations']) or '未见生命周期操作')
        for risk in item['risks'] + item['unknown']:
            print('  ' + risk)
    checked = any(i['entries'] or i['operations'] for i in report['packages'])
    report['status'] = ('unknown' if not checked or any(i['unknown'] for i in report['packages']) else
                        'risk' if any(i['risks'] for i in report['packages']) else 'no-findings')
    output = mod.work / 'Lifecycle.json'
    output.write_text(json_text(report), encoding='utf-8')
    print(report['status'], report['scope'], output)
    if not checked:
        print('未检查到可分析的蓝图执行线或字节码，不能判为安全。')
    if args.strict and report['status'] != 'no-findings':
        raise ValueError('生命周期存在风险或检查不完整：' + str(output))


def lifecycle(args):
    if args.pak:
        return check(args)
    with exclusive(ue=True):
        check(args)


def register(commands):
    parser = commands.add_parser('lifecycle-check', help='静态核对蓝图退场、定时器、委托、控件与延迟回调')
    parser.add_argument('id')
    parser.add_argument('--pak', type=Path, help='检查指定 Cook 包；默认检查已保存的编辑器源图')
    parser.add_argument('--strict', action='store_true', help='风险或无法检查时返回非零')
    parser.set_defaults(handler=lifecycle)
