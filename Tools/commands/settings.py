"""Validate starter.hub.settings before creating any manifest or asset."""
import math
import re
import struct


_FIELDS = {'key', 'label', 'type', 'default'}
_EXTRA = {'bool': set(), 'number': {'min', 'max'}, 'text': set(), 'choice': {'options'}}


def _line(value):
    return isinstance(value, str) and not re.search(r'[\x00-\x1f\ud800-\udfff]', value)


def _number(value, path):
    # Slider bounds and Blueprint variables are single precision, not JSON doubles.
    if type(value) in (int, float):
        try:
            result = struct.unpack('<f', struct.pack('<f', value))[0]
            if math.isfinite(result) and (not value or abs(result) >= 2 ** -126):
                return result
        except (OverflowError, struct.error):
            pass
    raise ValueError(path + ' 必须是 UE Float 可表示的有限数字。')


def validate(settings):
    if not isinstance(settings, list) or not 1 <= len(settings) <= 16:
        raise ValueError('hub.settings 必须是包含 1–16 个字段的数组。')
    seen = set()
    for index, item in enumerate(settings):
        path = 'hub.settings[{}]'.format(index)
        kind = item.get('type') if isinstance(item, dict) else None
        if not isinstance(kind, str) or kind not in _EXTRA:
            raise ValueError(path + '.type 必须是 bool、number、text 或 choice。')
        required = _FIELDS | _EXTRA[kind]
        if item.keys() != required:
            raise ValueError(path + ' 必须且只能包含：' + '、'.join(sorted(required)))
        key = item['key']
        if not isinstance(key, str) or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,39}', key):
            raise ValueError(path + '.key 必须以英文字母开头，仅用字母、数字、下划线，最多 40 位。')
        if key.lower() in seen:
            raise ValueError(path + '.key 重复（不区分大小写）：' + key)
        seen.add(key.lower())
        if not _line(item['label']) or not item['label'].strip():
            raise ValueError(path + '.label 必须是非空单行文字。')
        default = item['default']
        if kind == 'bool' and type(default) is not bool:
            raise ValueError(path + '.default 必须是 true 或 false。')
        if kind == 'number':
            low = _number(item['min'], path + '.min')
            high = _number(item['max'], path + '.max')
            _number(default, path + '.default')
            if low >= high or not item['min'] <= default <= item['max']:
                raise ValueError(path + ' 要求 min < max 且 min ≤ default ≤ max。')
            _number(high - low, path + ' 滑块跨度')
        if kind == 'text' and not _line(default):
            raise ValueError(path + '.default 必须是单行字符串，允许空串。')
        if kind == 'choice':
            options = item['options']
            if (not isinstance(options, list) or not 2 <= len(options) <= 16 or
                    any(not _line(s) or not s.strip() for s in options) or len(set(options)) != len(options)):
                raise ValueError(path + '.options 需要 2–16 个不重复的非空单行字符串。')
            if default not in options:
                raise ValueError(path + '.default 必须是 options 中的字符串。')
