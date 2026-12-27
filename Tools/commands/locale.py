"""One mod-owned game namespace, stored inline so builds never depend on a translator's CSV."""
from collections import Counter
import csv
from pathlib import Path
import re
import tempfile

from core import mod
from core.engine import exclusive


FIELDS = {'generator', 'namespace', 'cultures', 'rows', 'preview_key'}
METADATA = ['Namespace', 'Baseline']
CULTURE = re.compile(r'[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-(?:[A-Z]{2}|[0-9]{3}))?')
IDENTITY = re.compile(r'[\w-]+(?:\[\d+\])*(?:\.[\w-]+(?:\[\d+\])*)*')
ARGUMENT = re.compile(r'`[`{}|]|\{(\w+)\}|[{}]')


def arguments(text, where):
    names = Counter()
    for match in ARGUMENT.finditer(text):
        if match.group(1):
            names[match.group(1)] += 1
        elif match.group() in ('{', '}'):
            raise ValueError('{}：占位符应为 {{Name}} 或 {{0}}，字面大括号用反引号转义。'.format(where))
    return names


def layout(data):
    namespace, cultures, rows = (data.get(k) for k in ('namespace', 'cultures', 'rows'))
    if not isinstance(namespace, str) or not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*', namespace):
        raise ValueError('namespace 应为固定的自有名称，如 MyStudio.MyMod。')
    if (not isinstance(cultures, list) or not cultures or cultures[0] != 'en' or
            any(not isinstance(c, str) or not CULTURE.fullmatch(c) for c in cultures)):
        raise ValueError('表头应为 Key,en,语言代码…，如 zh-CN、zh-Hant、ja。')
    if len(set(cultures)) != len(cultures):
        raise ValueError('语言列重复。')
    if not isinstance(rows, list) or not rows:
        raise ValueError('本地化表不能为空。')
    keys = set()
    for index, row in enumerate(rows, 1):
        if (not isinstance(row, list) or len(row) != len(cultures) + 1 or
                any(not isinstance(s, str) or '\0' in s for s in row)):
            raise ValueError('第 {} 条记录列数不符、不是字符串或含 NUL。'.format(index))
        key = row[0]
        if not IDENTITY.fullmatch(key) or key in keys:
            raise ValueError('第 {} 条记录的键无效或重复：{!r}'.format(index, key))
        keys.add(key)
        for col, culture in enumerate(cultures, 1):
            text = row[col]
            if col > 1 and not text:
                continue
            where = '{} / {}'.format(key, culture)
            if not text.strip():
                raise ValueError(where + '：源文不能为空，译文缺失请留空而非空白字符。')
            names = arguments(text, where)
            if col == 1:
                expected = names
            elif names != expected:
                raise ValueError('{}：占位符名称或次数不符，预期 {}，实际 {}。'.format(where, dict(expected), dict(names)))
    assets = list(mod.ENTRIES)
    imports = {}
    if 'preview_key' in data:
        key = data['preview_key']
        if not isinstance(key, str) or key not in keys:
            raise ValueError('预览键不存在：{!r}'.format(key))
        assets.append('WBP_Locale')
        imports = {entry: ['WBP_Locale'] for entry in mod.ENTRIES}
    return FIELDS, assets, [], imports


def current(name):
    recipe = mod.Mod(name)
    if recipe.generator != 'locale':
        raise ValueError('只允许使用 locale 自有清单：' + name)
    return recipe


def export_csv(args):
    recipe = current(args.id)
    data = recipe.data
    metadata = [data['namespace'], mod.sha256(recipe.path)]
    with args.out.open('x', encoding='utf-8-sig', newline='') as stream:
        try:
            writer = csv.writer(stream)
            writer.writerow([*METADATA, 'Key', *data['cultures']])
            for row in data['rows']:
                writer.writerow([*metadata, *row])
        except BaseException:
            stream.close()
            args.out.unlink()
            raise
    print('{} 条译文记录 → {}'.format(len(data['rows']), args.out))


def read_table(path, namespace, baseline):
    rows = []
    try:
        with path.open(encoding='utf-8-sig', newline='') as stream:
            reader = csv.reader(stream, strict=True)
            header = next(reader, [])
            prefix = METADATA if baseline else []
            if header[:len(prefix) + 2] != [*prefix, 'Key', 'en']:
                raise ValueError('已有清单必须先 locale-export 再编辑，保留 Namespace,Baseline,Key,en。'
                                 if baseline else '新表应以 Key,en 开头。')
            for record in reader:
                if len(record) != len(header):
                    raise ValueError('CSV 第 {} 行列数不符。'.format(reader.line_num))
                if baseline and record[:2] != [namespace, baseline]:
                    raise ValueError('CSV 第 {} 行命名空间或基线已变化，请重新导出。'.format(reader.line_num))
                rows.append(record[len(prefix):])
    except csv.Error as error:
        raise ValueError('CSV 格式错误：{}'.format(error)) from error
    return {'generator': 'locale', 'namespace': namespace, 'cultures': header[len(prefix) + 1:], 'rows': rows}


def check_update(previous, data):
    columns = {name: index for index, name in enumerate(data['cultures'], 1)}
    missing = set(previous['cultures']) - columns.keys()
    if missing:
        raise ValueError('不能删除语言列：' + ', '.join(sorted(missing)))
    rows = {row[0]: row for row in data['rows']}
    for old in previous['rows']:
        key = old[0]
        if key not in rows or rows[key][1] != old[1]:
            raise ValueError('不能删除或更名现有键，也不能改写源文：' + key)
        for index, name in enumerate(previous['cultures'], 1):
            if old[index] and not rows[key][columns[name]]:
                raise ValueError('不能清空已有译文：{} / {}'.format(key, name))


def report(data, strict):
    missing = 0
    for row in data['rows']:
        gaps = [culture for culture, text in zip(data['cultures'], row[1:]) if not text]
        if gaps:
            print('缺译，将按 UE 语言优先级回退：{} / {}'.format(row[0], ', '.join(gaps)))
            missing += len(gaps)
    if strict and missing:
        raise ValueError('严格模式拒绝 {} 处缺译。'.format(missing))
    print('{}：{} 个键，{} 列语言，{} 处缺译。'.format(data['namespace'], len(data['rows']), len(data['cultures']), missing))


def process(args):
    if args.csv is None:
        if args.namespace is not None or args.preview_key is not None:
            raise ValueError('预检 --namespace 或 --preview-key 时需要 CSV。')
        return report(current(args.id).data, args.strict)
    path = mod.manifest_path(args.id)
    previous = current(args.id).data if path.exists() else None
    baseline = mod.sha256(path) if previous else None
    namespace = previous['namespace'] if previous else args.id
    if args.namespace is not None:
        if previous and namespace != args.namespace:
            raise ValueError('不能更改已有命名空间。')
        namespace = args.namespace
    data = read_table(args.csv, namespace, baseline)
    preview = args.preview_key if args.preview_key is not None else (previous or {}).get('preview_key')
    if preview is not None:
        data['preview_key'] = preview
    layout(data)
    if previous:
        check_update(previous, data)
    report(data, args.strict)
    if args.task == 'locale-check':
        return
    if not previous:
        return mod.write_recipe(args.id, data)
    if previous == data:
        print('内容未变化，保留原清单。')
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        temp = Path(folder) / path.name
        temp.write_text(mod.json_text(data), encoding='utf-8')
        if mod.sha256(path) != baseline:
            raise ValueError('导入期间清单已改变，请重新导出。')
        temp.replace(path)
    print('{} 已更新，重新生成请执行 modkit.cmd build {}'.format(path, args.id))


def handle(args):
    with exclusive():
        if args.task == 'locale-export':
            return export_csv(args)
        return process(args)


def register(commands):
    export = commands.add_parser('locale-export', help='导出自有 Polyglot 清单为带基线的 UTF-8 CSV')
    export.add_argument('id')
    export.add_argument('--out', type=Path, required=True, help='新建 CSV，不覆盖已有文件')
    export.set_defaults(handler=handle)
    for task, help_text in [('locale-import', '从 CSV 创建或安全更新 Polyglot 清单'),
                            ('locale-check', '核对清单或预检 CSV，列出缺译及占位符错误')]:
        parser = commands.add_parser(task, help=help_text)
        parser.add_argument('id')
        parser.add_argument('csv', type=Path, nargs='?' if task == 'locale-check' else None, help='UTF-8 CSV')
        parser.add_argument('--namespace', help='首次导入的自有命名空间，默认与 ID 一致')
        parser.add_argument('--preview-key', help='额外生成一个短暂显示该键的 UMG 提示')
        parser.add_argument('--strict', action='store_true', help='拒绝任何空译文')
        parser.set_defaults(handler=handle)
