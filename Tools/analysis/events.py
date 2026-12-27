"""Decode the tagged UE 4.27 SG_WatchEvents record without loading UObject data."""
from __future__ import annotations

from io import BytesIO
import math
from pathlib import Path
import re
import struct


_CAPACITY = 256  # DRGWatch::Capacity
_MAX_SIZE = 16 * 1024 * 1024
_STRINGS = {'WatchSide', 'WatchClass', 'WatchMember', 'WatchEvent', 'WatchSignature'}
_NUMBERS = {'IntProperty': '<i', 'Int64Property': '<q', 'FloatProperty': '<f',
            'ByteProperty': '<B', 'BoolProperty': '<B'}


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

    def header(self, mod_id):
        if self.take(4) != b'GVAS' or self.integer() != 2 or self.integer() != 522:
            raise ValueError('不是 UE 4.27 SaveGame')
        major, minor, _, _ = struct.unpack('<HHHI', self.take(10))
        self.string()  # engine branch
        if (major, minor) != (4, 27) or self.integer() != 3:
            raise ValueError('不是 UE 4.27 自定义版本表')
        self.take(20 * self.integer())  # optimized custom versions: GUID + int32
        if self.string() != '/Game/{}/SG_WatchEvents.SG_WatchEvents_C'.format(mod_id):
            raise ValueError('事件存档的蓝图或 Mod ID 不匹配')

    def column(self, kind):
        count = self.integer()
        if not 1 <= count <= _CAPACITY:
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

    def fields(self):
        data, types = {}, {}
        while True:
            name = self.string()
            if name == 'None':
                break
            kind = self.string()
            if name in data:
                raise ValueError('事件存档字段重复：' + name)
            if name in _STRINGS:
                expected = 'StrProperty'
            elif name == 'WatchTotal':
                expected = 'IntProperty'
            elif name in ('WatchTargets', 'WatchTimes', 'WatchValues') or re.fullmatch(r'WatchArg[0-9]{1,3}', name):
                expected = 'ArrayProperty'
            else:
                raise ValueError('事件存档含未知字段：' + name)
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
                data[name] = self.column(types[name])
            else:
                data[name] = self.integer() if kind == 'IntProperty' else self.string()
            if self.stream.tell() - start != size:
                raise ValueError('事件存档字段长度错误：' + name)
        if not _STRINGS.issubset(data) or 'WatchTotal' not in data or self.integer() or self.stream.read(1):
            raise ValueError('事件存档缺少字段或尾部无效')
        return data, types


def read_events(path: Path, mod_id: str) -> list[dict]:
    """Return the last 256 events in emission order, not physical ring order."""
    save = _Save(path)
    save.header(mod_id)
    data, types = save.fields()
    total = data['WatchTotal']
    if total <= 0 or data['WatchSide'] not in ('Host', 'Client', 'Standalone'):
        raise ValueError('事件存档没有样本或端别无效')
    if not re.fullmatch(r'/Script/(Engine|FSD|FSDEngine)\.[A-Za-z]\w*', data['WatchClass']) or not all(
            re.fullmatch(r'[A-Za-z]\w*', data[name]) for name in ('WatchEvent', 'WatchMember')):
        raise ValueError('事件存档的目标、成员或事件名无效')
    member_type, *signature = data['WatchSignature'].split(';')
    expected = {'WatchTimes': 'FloatProperty', 'WatchTargets': 'StrProperty', 'WatchValues': member_type}
    params, unsupported = {}, {}
    for i, field in enumerate(signature):
        name, _, kind = field.partition(':')
        if not name or not kind or name in params or name in unsupported or kind == '!':
            raise ValueError('事件存档参数签名无效')
        if kind.startswith('!'):
            unsupported[name] = kind[1:]
        else:
            column = 'WatchArg{}'.format(i)
            expected[column] = kind
            params[name] = column
    count = min(total, _CAPACITY)
    if member_type not in _NUMBERS or types != expected or any(len(data[name]) != count for name in expected):
        raise ValueError('事件存档签名、列类型或样本数不一致')
    if not all(data['WatchTargets']):
        raise ValueError('事件存档缺少目标对象名')
    rows = []
    for offset in range(total - count, total):
        index = offset % _CAPACITY
        rows.append({'seq': offset + 1, 'time': data['WatchTimes'][index], 'side': data['WatchSide'],
                     'target_class': data['WatchClass'], 'target': data['WatchTargets'][index],
                     'event': data['WatchEvent'], 'member': data['WatchMember'], 'value': data['WatchValues'][index],
                     'params': {key: data[column][index] for key, column in params.items()},
                     'unsupported': unsupported.copy()})
    return rows
