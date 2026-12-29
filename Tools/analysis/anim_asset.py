"""Read local, versioned UE5 editor animation tracks and UE4 analyze Skeleton exports."""
import base64
import struct


def _check(ok, what):
    if not ok:
        raise ValueError('动画资产格式错误：' + what)


def _fname(names, index, number):
    _check(type(index) is int and 0 <= index < len(names) and type(number) is int and number >= 0,
           'FName 索引越界')
    name = names[index]
    _check(isinstance(name, str) and name, 'FName 表')
    return name + ('_' + str(number - 1) if number else '')


class _Reader:
    def __init__(self, data, names=()):
        self.data = memoryview(data)
        self.names = names
        self.pos = 0

    def take(self, size):
        start = self.pos
        _check(0 <= size <= len(self.data) - start, '截断或长度越界 @' + str(start))
        self.pos += size
        return self.data[start:self.pos]

    def unpack(self, fmt):
        record = struct.Struct('<' + fmt)
        return record.unpack(self.take(record.size))

    def integer(self):
        return self.unpack('i')[0]

    def name(self):
        return _fname(self.names, *self.unpack('ii'))

    def string(self):
        count = self.integer()
        if not count:
            return ''
        raw = self.take(count if count > 0 else -2 * count)
        text = bytes(raw).decode('utf-8' if count > 0 else 'utf-16le')
        _check(text.endswith('\0'), 'FString 末尾')
        return text[:-1]

    def tag(self):
        name = self.name()
        if name == 'None':
            return None
        kind = self.name()
        size, index = self.unpack('ii')
        _check(index == 0, name + ' 不支持静态数组')
        subtype = None
        if kind == 'StructProperty':
            subtype = self.name()
            self.take(16)  # StructGuid
        elif kind in ('ArrayProperty', 'ByteProperty', 'EnumProperty', 'SetProperty'):
            subtype = self.name()
        elif kind == 'MapProperty':
            self.name()
            self.name()
        elif kind == 'BoolProperty':
            self.take(1)
        has_guid = self.unpack('B')[0]
        _check(has_guid in (0, 1), name + ' HasPropertyGuid')
        if has_guid:
            self.take(16)
        return name, kind, subtype, _Reader(self.take(size), self.names)

    def properties(self):
        fields = {}
        tag = self.tag()
        while tag:
            name, kind, subtype, payload = tag
            _check(name not in fields, '重复属性 ' + name)
            fields[name] = (kind, subtype, payload)
            tag = self.tag()
        return fields

    def end(self, name):
        _check(self.pos == len(self.data), name + ' 长度不匹配')


def _field(fields, name, kind, subtype=None):
    _check(name in fields and fields[name][:2] == (kind + 'Property', subtype), name + ' 标签类型')
    return fields[name][2]


def _int(fields, name):
    reader = _field(fields, name, 'Int')
    value = reader.integer()
    reader.end(name)
    return value


def _array(fields, name, struct_type):
    reader = _field(fields, name, 'Array', 'StructProperty')
    count = reader.integer()
    tag = reader.tag()
    _check(count > 0 and tag and tag[:3] == (name, 'StructProperty', struct_type), name + ' 内部元素')
    reader.end(name)
    return count, tag[3]


def _keys(fields, name, frames, width):
    count, values = _array(fields, name, 'Quat4f' if width == 4 else 'Vector3f')
    _check(count in (1, frames), name + ' 需要一组常量或完整采样')
    result = list(values.unpack(str(width * count) + 'f'))
    values.end(name)
    return result


def _model(data):
    r = _Reader(data)
    tag, legacy, _, ue4, ue5, licensee = r.unpack('I5i')
    _check((tag, legacy, ue4, ue5, licensee) == (0x9e2a83c1, -8, 522, 1004, 0),
           '仅支持未 Cook 的 UE5 版本 522/1004；其他版本请转原始采样 JSON')
    r.take(r.integer() * 20)  # optimized custom versions: GUID + int32
    header = r.integer()
    r.string()
    flags, name_count, name_offset = r.unpack('Iii')
    _check(not flags & (0x80000000 | 0x2000 | 0x200) and 0 < header <= len(data),
           '不接受 Cook、无标签属性或分离数据')
    r.string()  # localization id
    _, _, exports, export_offset, imports, import_offset = r.unpack('6i')
    _check(0 < name_count and 0 < imports and 0 < exports and r.pos <= name_offset < header and
           0 <= import_offset < import_offset + imports * 40 <= header and
           0 <= export_offset < export_offset + exports * 108 <= header, '包头表偏移')
    names = []
    table = _Reader(r.data[name_offset:header])
    for _ in range(name_count):
        names.append(table.string())
        table.take(4)  # serialized name hashes
    # FObjectImport / FObjectExport records for version 1004. Locate the model by class and outer,
    # never by scanning arbitrary bytes for a property name.
    table = _Reader(r.data[import_offset:header], names)
    classes = {}
    for index in range(1, imports + 1):
        package, kind = table.name(), table.name()
        table.integer()
        name = table.name()
        table.name()
        table.integer()
        if (package, kind) == ('/Script/CoreUObject', 'Class'):
            classes[-index] = name
    exports_table = []
    for index in range(exports):
        start = export_offset + index * 108
        record = _Reader(r.data[start:start + 108], names)
        cls, _, _, outer = record.unpack('4i')
        record.name()
        _, size, offset = record.unpack('Iqq')
        exports_table.append((classes.get(cls), outer, size, offset))
    models = [(size, offset) for cls, outer, size, offset in exports_table
              if cls == 'AnimDataModel' and 0 < outer <= exports and exports_table[outer - 1][0] == 'AnimSequence']
    _check(len(models) == 1, '需要单个 AnimSequence 的 AnimDataModel')
    size, offset = models[0]
    _check(header <= offset < offset + size <= len(data), 'AnimDataModel 导出越界')
    return _Reader(data[offset:offset + size], names).properties()


def editor_tracks(data):
    model = _model(data)
    rate = _field(model, 'FrameRate', 'Struct', 'FrameRate')
    fields = rate.properties()
    rate.end('FrameRate')
    numerator = _int(fields, 'Numerator')
    denominator = _int(fields, 'Denominator') if 'Denominator' in fields else 1
    frames = _int(model, 'NumberOfKeys')
    _check(numerator > 0 and denominator > 0 and 2 <= frames <= 65535 and
           _int(model, 'NumberOfFrames') == frames - 1, '帧率、采样数或时段数')
    count, reader = _array(model, 'BoneAnimationTracks', 'BoneAnimationTrack')
    tracks, indices = {}, set()
    for _ in range(count):
        fields = reader.properties()
        name_field = _field(fields, 'Name', 'Name')
        name = name_field.name()
        name_field.end('Name')
        index = _int(fields, 'BoneTreeIndex')
        _check(index >= 0 and index not in indices and name not in tracks, '重复或无效骨轨 ' + name)
        indices.add(index)
        raw = _field(fields, 'InternalTrackData', 'Struct', 'RawAnimSequenceTrack')
        keys = raw.properties()
        raw.end('InternalTrackData')
        track = {'p': _keys(keys, 'PosKeys', frames, 3), 'q': _keys(keys, 'RotKeys', frames, 4)}
        if 'ScaleKeys' in keys:
            track['s'] = _keys(keys, 'ScaleKeys', frames, 3)
        tracks[name] = track
    reader.end('BoneAnimationTracks')
    return frames, numerator / denominator, tracks


def skeleton(data):
    """UE4.27 USkeleton::ReferenceSkeleton, not the socket or mesh exports."""
    _check(data.get('ObjectVersion') == 'VER_UE4_CORRECT_LICENSEE_FLAG' and
           data.get('ObjectVersionUE5') == 'UNKNOWN', '仅支持 UE4.27 analyze 骨架')
    imports, exports, names = (data.get(k) for k in ('Imports', 'Exports', 'NameMap'))
    _check(all(isinstance(x, list) for x in (imports, exports, names)), '缺少包表')
    classes = {-i for i, imp in enumerate(imports, 1) if isinstance(imp, dict) and
               imp.get('ObjectName') == 'Skeleton' and imp.get('ClassName') == 'Class'}
    chunks = [obj.get('Extras') for obj in exports if isinstance(obj, dict) and
              type(obj.get('ClassIndex')) is int and obj['ClassIndex'] in classes and
              isinstance(obj.get('$type'), str) and obj['$type'].split(',')[0].endswith('.NormalExport')]
    _check(len(chunks) == 1 and isinstance(chunks[0], str), '未找到唯一 Skeleton.NormalExport')
    reader = _Reader(base64.b64decode(chunks[0], validate=True), names)
    count = reader.integer()
    _check(0 < count <= 65535, '骨骼数量')
    rig = [{'bone': reader.name(), 'parent': reader.integer()} for _ in range(count)]
    _check(reader.integer() == count, '参考姿势数量')
    for bone in rig:
        transform = reader.unpack('10f')
        bone.update(q=list(transform[:4]), p=list(transform[4:7]), s=list(transform[7:]))
    return rig
