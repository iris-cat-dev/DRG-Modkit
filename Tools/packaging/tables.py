"""Long-form CSV for sparse changes to existing, named cooked DataTable cells."""
import csv
import hashlib
import json
from pathlib import Path
import tempfile

from analysis.assets import stock_pak
from core.engine import WORK
from core.mod import write_recipe
from core.pak import repak
from packaging.patch import apply, baseline, cell_key, decode, fields, table_cells


COLUMNS = ['package', 'table', 'row', 'column', 'type', 'before', 'after', 'sha256']


def tables(paths, source):
    pak = stock_pak(source)
    names = set(repak('list', pak))
    WORK.mkdir(parents=True, exist_ok=True)
    seen = set()
    for path in paths:
        if path.casefold() in seen:
            raise ValueError('重复的表路径：' + path)
        seen.add(path.casefold())
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            asset, hashes = baseline(pak, path, Path(tmp), names)
            doc = decode(asset, asset.with_suffix('.json'))
        fingerprint = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode('ascii')).hexdigest()
        yield path, doc, hashes, fingerprint


def export_csv(paths, pak, out):
    count = 0
    with out.open('x', encoding='utf-8-sig', newline='') as stream:
        try:
            writer = csv.writer(stream)
            writer.writerow(COLUMNS)
            for path, doc, _, fingerprint in tables(paths, pak):
                available = fields(doc)
                start = count
                for table, row, col, _ in table_cells(doc):
                    key = cell_key(table, row, col)
                    if key not in available:
                        continue
                    _, kind, value = available[key]
                    if kind == 'Object':
                        continue
                    if any(name.lstrip().startswith(('=', '+', '-', '@')) for name in (table, row, col)):
                        raise ValueError('表名、行名或列名可能被电子表格解释为公式：' + key)
                    writer.writerow([path, table, row, col, kind, json.dumps(value, ensure_ascii=False), '', fingerprint])
                    count += 1
                if start == count:
                    raise ValueError('未找到可编辑的 DataTable 单元格：' + path)
        except BaseException:
            stream.close()
            out.unlink()
            raise
    print('{} 个单元格 → {}，只填写需要修改的 after 列。'.format(count, out))


def changes(path):
    grouped = {}
    seen = set()
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames != COLUMNS:
            raise ValueError('CSV 列不匹配，请用 table-export 生成模板。')
        for record in reader:
            if None in record or None in record.values():
                raise ValueError('CSV 第 {} 行列数不匹配。'.format(reader.line_num))
            package = record['package']
            key = cell_key(record['table'], record['row'], record['column'])
            if (package, key) in seen:
                raise ValueError('重复的单元格：' + key)
            seen.add((package, key))
            if not record['after'].strip():
                continue
            try:
                edit = {'field': key, 'type': record['type'], 'before': json.loads(record['before']),
                        'after': json.loads(record['after'])}
            except ValueError as error:
                raise ValueError('CSV 第 {} 行需要 JSON 值：{}'.format(reader.line_num, error)) from error
            digest, edits = grouped.setdefault(package, (record['sha256'], []))
            if digest != record['sha256']:
                raise ValueError('同一表混用了不同的基线：' + package)
            edits.append(edit)
    if not grouped:
        raise ValueError('没有填写任何 after 值。')
    return grouped


def plan_csv(name, csv_path, pak):
    try:
        grouped = changes(csv_path)
    except csv.Error as error:
        raise ValueError('CSV 格式错误：{}'.format(error)) from error
    patches = {}
    for path, doc, hashes, fingerprint in tables(grouped, pak):
        digest, edits = grouped[path]
        if digest != fingerprint:
            raise ValueError('CSV 对应的源包已改变：' + path)
        if path.split('/')[2].casefold() == name.casefold():
            raise ValueError('覆盖包不能在自己的 Mod 目录内。')
        cells = {cell_key(table, row, col) for table, row, col, _ in table_cells(doc)}
        for edit in edits:
            if edit['field'] not in cells:
                raise ValueError('找不到表格单元：' + edit['field'])
        apply(doc, edits)
        patches[path[6:]] = {'sha256': hashes, 'edits': edits}
    write_recipe(name, {'generator': 'patch', 'patches': patches}, pak)
