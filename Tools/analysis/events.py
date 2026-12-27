"""Decode tagged UE 4.27 watch and multi-source trace SaveGames without loading UObject data."""
from __future__ import annotations

from io import BytesIO
import math
from pathlib import Path
import re
import struct


_CAPACITY = 256  # DRGWatch::Capacity
_MAX_SIZE = 16 * 1024 * 1024
_STRINGS = {'WatchSide', 'WatchClass', 'WatchMember', 'WatchEvent', 'WatchSignature'}
TRACE_LIMIT = 8
_TRACE_STRINGS = {'WatchSide', 'TraceOrigin', 'TraceEntry', 'TraceSession'}
_SOURCE_STRINGS = (_STRINGS - {'WatchSide'}) | {'WatchName'}
_NUMBERS = {'IntProperty': '<i', 'Int64Property': '<q', 'FloatProperty': '<f',
            'ByteProperty': '<B', 'BoolProperty': '<B'}


def _field_type(name, trace):
    if trace:
        if name in _TRACE_STRINGS:
            return 'StrProperty'
        if name in ('WatchTotal', 'TraceCount'):
            return 'IntProperty'
        if not re.fullmatch(r'T[0-7]Watch\w+', name):
            raise ValueError('轨迹存档含未知字段：' + name)
        name = name[2:]
        if name == 'WatchSeq':
            return 'ArrayProperty'
    if name in (_SOURCE_STRINGS if trace else _STRINGS):
        return 'StrProperty'
    if name == 'WatchTotal':
        return 'IntProperty'
    if name in ('WatchTargets', 'WatchTimes', 'WatchValues') or re.fullmatch(r'WatchArg[0-9]{1,3}', name):
        return 'ArrayProperty'
    raise ValueError('事件存档含未知字段：' + name)


class _Save:
    def __init__(self, path):
        try:
            with path.open('rb') as handle:
                raw = handle.read(_MAX_SIZE + 1)
        except OSError as exc:
            raise ValueError('无法读取事件存档：{}'.format(exc)) from exc
        if len(raw) > _MAX_SIZE:
            raise ValueError('事件存档过大')
        self.stream = BytesIO(raw)
        self.size = len(raw)

    def take(self, size):
        if size < 0 or size > self.size - self.stream.tell():
            raise ValueError('事件存档截断或长度无效')
        return self.stream.read(size)

    def integer(self):
        return int.from_bytes(self.take(4), 'little', signed=True)

    def string(self):
        count = self.integer()
        if not count:
            return ''
        if abs(count) > 65536:
            raise ValueError('事件存档字符串过长')
        text = self.take(count).decode('ascii') if count > 0 else self.take(-2 * count).decode('utf-16-le')
        if not text.endswith('\0') or '\0' in text[:-1]:
            raise ValueError('事件存档的 FString 无效')
        return text[:-1]

    def header(self, mod_id, asset='SG_WatchEvents'):
        if self.take(4) != b'GVAS' or self.integer() != 2 or self.integer() != 522:
            raise ValueError('不是 UE 4.27 SaveGame')
        major, minor, _, _ = struct.unpack('<HHHI', self.take(10))
        self.string()  # engine branch
        if (major, minor) != (4, 27) or self.integer() != 3:
            raise ValueError('不是 UE 4.27 自定义版本表')
        self.take(20 * self.integer())  # optimized custom versions: GUID + int32
        if self.string() != '/Game/{0}/{1}.{1}_C'.format(mod_id, asset):
            raise ValueError('事件存档的蓝图或 Mod ID 不匹配')

    def column(self, kind, allow_empty):
        count = self.integer()
        if not (0 if allow_empty else 1) <= count <= _CAPACITY:
            raise ValueError('事件存档数组长度无效')
        if kind == 'StrProperty':
            return [self.string() for _ in range(count)]
        if kind not in _NUMBERS:
            raise ValueError('事件存档数组类型无效：' + kind)
        fmt = _NUMBERS[kind]
        values = [value for value, in struct.iter_unpack(fmt, self.take(count * struct.calcsize(fmt)))]
        if kind == 'BoolProperty':
            if any(x > 1 for x in values):
                raise ValueError('事件存档布尔值无效')
            return [bool(x) for x in values]
        if kind == 'FloatProperty' and not all(map(math.isfinite, values)):
            raise ValueError('事件存档含非有限浮点数')
        return values

    def fields(self, trace=False):
        data, types = {}, {}
        while True:
            name = self.string()
            if name == 'None':
                break
            kind = self.string()
            if name in data:
                raise ValueError('事件存档字段重复：' + name)
            expected = _field_type(name, trace)
            if kind != expected:
                raise ValueError('事件存档字段类型错误：' + name)
            size, index = self.integer(), self.integer()
            if kind == 'ArrayProperty':
                types[name] = self.string()
            guid = self.take(1)
            if index or guid not in (b'\x00', b'\x01'):
                raise ValueError('事件存档字段索引或 GUID 标志无效：' + name)
            if guid == b'\x01':
                self.take(16)
            start = self.stream.tell()
            if kind == 'ArrayProperty':
                data[name] = self.column(types[name], trace)
            else:
                data[name] = self.integer() if kind == 'IntProperty' else self.string()
            if self.stream.tell() - start != size:
                raise ValueError('事件存档字段长度错误：' + name)
        required = _TRACE_STRINGS | {'TraceCount'} if trace else _STRINGS | {'WatchTotal'}
        if not required.issubset(data) or self.integer() or self.stream.read(1):
            raise ValueError('事件存档缺少字段或尾部无效')
        return data, types


def read_events(path: Path, mod_id: str) -> list[dict]:
    """Return the last 256 events in emission order, not physical ring order."""
    save = _Save(path)
    save.header(mod_id)
    data, types = save.fields()
    return _samples(data, types)


def _samples(data, types, trace=False):
    total = data['WatchTotal']
    if total < (0 if trace else 1) or data['WatchSide'] not in ('Host', 'Client', 'Standalone'):
        raise ValueError('事件存档没有样本或端别无效')
    if not re.fullmatch(r'/Script/(Engine|FSD|FSDEngine)\.[A-Za-z]\w*', data['WatchClass']) or not all(
            re.fullmatch(r'[A-Za-z]\w*', data[name]) for name in ('WatchEvent', 'WatchMember')):
        raise ValueError('事件存档的目标、成员或事件名无效')
    member_type, *signature = data['WatchSignature'].split(';')
    expected = {'WatchTimes': 'FloatProperty', 'WatchTargets': 'StrProperty', 'WatchValues': member_type}
    if trace:
        expected['WatchSeq'] = 'IntProperty'
    params, unsupported = {}, {}
    for i, field in enumerate(signature):
        name, _, kind = field.partition(':')
        if not name or not kind or name in params or name in unsupported or kind == '!':
            raise ValueError('事件存档参数签名无效')
        if kind.startswith('!'):
            unsupported[name] = kind[1:]
        else:
            if kind not in _NUMBERS and kind != 'StrProperty':
                raise ValueError('事件存档参数类型无效：' + kind)
            column = 'WatchArg{}'.format(i)
            expected[column] = kind
            params[name] = column
    count = min(total, _CAPACITY)
    # UE may elide unchanged empty arrays when serializing against the CDO.
    if trace and not count and not types:
        expected = {}
    if member_type not in _NUMBERS or types != expected or any(len(data[name]) != count for name in expected):
        raise ValueError('事件存档签名、列类型或样本数不一致')
    if count and not all(data['WatchTargets']):
        raise ValueError('事件存档缺少目标对象名')
    rows = []
    for offset in range(total - count, total):
        index = offset % _CAPACITY
        seq = data['WatchSeq'][index] if trace else offset + 1
        if trace and (seq < offset + 1 or (rows and seq <= rows[-1]['seq'])):
            raise ValueError('来源内的事件序号重复或倒序')
        rows.append({'seq': seq, 'time': data['WatchTimes'][index], 'side': data['WatchSide'],
                     'target_class': data['WatchClass'], 'target': data['WatchTargets'][index],
                     'event': data['WatchEvent'], 'member': data['WatchMember'], 'value': data['WatchValues'][index],
                     'params': {key: data[column][index] for key, column in params.items()},
                     'unsupported': unsupported.copy()})
    return rows


def read_trace(path: Path, mod_id: str) -> dict:
    """Decode one entry lifetime. Never infer a shared session from two watch slots."""
    save = _Save(path)
    save.header(mod_id, 'SG_Trace')
    data, types = save.fields(trace=True)
    count, session, total = data['TraceCount'], data['TraceSession'], data.get('WatchTotal', 0)
    if not 2 <= count <= TRACE_LIMIT or total < 0 or any(
            key.startswith('T') and key[1].isdigit() and int(key[1]) >= count for key in data):
        raise ValueError('轨迹来源数量或事件总数无效')
    if (not re.fullmatch('[0-9a-fA-F]{32}', session) or int(session, 16) == 0 or
            data['TraceOrigin'] not in ('SDK', 'Game') or data['TraceEntry'] not in ('InitCave', 'InitSpacerig')):
        raise ValueError('轨迹场次、采集环境或入口无效')
    sources, events = [], []
    names, listeners = set(), set()
    for index in range(count):
        prefix = 'T{}'.format(index)
        fields = {k[2:]: v for k, v in data.items() if k.startswith(prefix)}
        columns = {k[2:]: v for k, v in types.items() if k.startswith(prefix)}
        if not _SOURCE_STRINGS.issubset(fields):
            raise ValueError('轨迹缺少来源描述：' + prefix)
        name = fields['WatchName']
        listener = (fields['WatchClass'].lower(), fields['WatchEvent'].lower())
        if not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,39}', name) or name.lower() in names or listener in listeners:
            raise ValueError('轨迹来源名无效或重复订阅：' + name)
        names.add(name.lower())
        listeners.add(listener)
        fields.setdefault('WatchTotal', 0)
        fields['WatchSide'] = data['WatchSide']
        sources.append({'name': name, 'target': fields['WatchClass'], 'event': fields['WatchEvent'],
                        'member': fields['WatchMember'], 'signature': fields['WatchSignature'],
                        'total': fields['WatchTotal']})
        for event in _samples(fields, columns, trace=True):
            event['source'] = name
            events.append(event)
    if total != sum(source['total'] for source in sources):
        raise ValueError('轨迹总数与各来源之和不符')
    events.sort(key=lambda row: row['seq'])
    # Each overwritten prefix must fit *before* that source's first retained
    # callback. A later gap cannot be attributed to a ring already encountered.
    overwritten = {s['name']: max(0, s['total'] - _CAPACITY) for s in sources}
    previous_seq, previous_time, gaps = 0, 0.0, 0
    for row in events:
        if row['seq'] <= previous_seq or row['seq'] > total or row['time'] < previous_time:
            raise ValueError('全局事件序号冲突、越界或世界时间倒退')
        gaps += row['seq'] - previous_seq - 1
        gaps -= overwritten.pop(row['source'], 0)
        if gaps < 0:
            raise ValueError('轨迹存在无法用环形覆盖解释的序号缺口')
        previous_seq, previous_time = row['seq'], row['time']
    return {'mod_id': mod_id, 'session': session.upper(), 'origin': data['TraceOrigin'], 'entry': data['TraceEntry'],
            'side': data['WatchSide'], 'total': total, 'sources': sources, 'events': events}
