"""Lossless RGB client captures and reproducible, pixel-aligned visual checks. No Pillow dependency."""
import hashlib
import struct
import zlib

from commands.lab_files import check, safe

SIGNATURE = b'\x89PNG\r\n\x1a\n'
MAX_PIXELS = 4096 * 4096


def png(width, height, rgb):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))

    stride = width * 3
    check(len(rgb) == height * stride, 'RGB 像素长度错误。')
    rows = bytearray()
    for i in range(0, len(rgb), stride):
        rows.append(0)
        rows.extend(rgb[i:i + stride])
    header = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    return SIGNATURE + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(rows, 4)) + chunk(b'IEND', b'')


def _unfilter(kind, row, previous, channels):
    if not kind:
        return
    check(1 <= kind <= 4, 'PNG 行滤波类型无效。')
    for i in range(len(row)):
        left = row[i - channels] if i >= channels else 0
        above = previous[i]
        if kind == 1:
            delta = left
        elif kind == 2:
            delta = above
        elif kind == 3:
            delta = (left + above) // 2
        else:  # Paeth predictor
            corner = previous[i - channels] if i >= channels else 0
            a, b, c = abs(above - corner), abs(left - corner), abs(left + above - 2 * corner)
            delta = left if a <= b and a <= c else above if b <= c else corner
        row[i] = (row[i] + delta) & 255


def image(path):
    """Read bounded non-interlaced RGB(A)8 PNG; Lab compares the displayed RGB bytes, not alpha."""
    check(safe(path).is_file() and path.stat().st_size <= 80 * 1024 ** 2, '需要不超过 80 MiB 的 PNG：' + str(path))
    data = path.read_bytes()
    width, height, color, packed, size = _chunks(data, path)
    check(size == len(data), 'PNG 结尾无效。')
    return width, height, _decode(width, height, color, packed), hashlib.sha256(data).hexdigest()


def has_contrast(rgb):
    # A uniform backdrop can have three different channel values.
    return rgb.count(rgb[:3]) * 3 != len(rgb)


def render_target(path, pixels):
    # UE 4.27 FImageUtils serializes GetAllocatedSize(), not Num(). Never pass the
    # unused allocator tail on to the video encoder or include it in evidence.
    data = safe(path).read_bytes()
    width, height, color, packed, size = _chunks(data, path)
    check((width, height) == (640, 640), '动作预览的渲染尺寸异常。')
    return data[:size], _decode(width, height, color, packed) if pixels else None


def _chunks(data, path):
    check(data.startswith(SIGNATURE), '不是 PNG：' + str(path))
    packed = bytearray()
    pos = len(SIGNATURE)
    while True:
        check(pos + 12 <= len(data), 'PNG 数据块不完整。')
        length, tag = struct.unpack_from('>I4s', data, pos)
        end = pos + 8 + length
        check(end + 4 <= len(data) and zlib.crc32(data[pos + 4:end]) == struct.unpack_from('>I', data, end)[0],
              'PNG 长度或 CRC 错误。')
        if pos == len(SIGNATURE):
            check(tag == b'IHDR' and length == 13, 'PNG 文件头无效。')
            width, height, depth, color, compression, filtering, interlace = struct.unpack_from('>IIBBBBB', data, pos + 8)
            check(0 < width * height <= MAX_PIXELS and depth == 8 and color in (2, 6) and
                  not (compression or filtering or interlace), '仅支持 ≤ 16777216 像素的 8 位 RGB/RGBA 非隔行 PNG。')
        elif tag == b'IDAT':
            packed.extend(data[pos + 8:end])
        elif tag == b'IEND':
            check(not length and packed, 'PNG 结尾无效。')
            return width, height, color, packed, end + 4
        else:
            check(tag == b'PLTE' or tag[0] & 32, '不支持的 PNG 关键块。')
        pos = end + 4


def _decode(width, height, color, packed):
    channels = 3 if color == 2 else 4
    stride = width * channels
    expected = (stride + 1) * height
    decoder = zlib.decompressobj()
    try:
        rows = decoder.decompress(packed, expected + 1)
    except zlib.error as error:
        raise ValueError('PNG 数据损坏：' + str(error)) from error
    check(len(rows) == expected and decoder.eof and not decoder.unused_data, 'PNG 解压长度错误。')
    rgb = bytearray()
    previous = bytearray(stride)
    for i in range(0, expected, stride + 1):
        row = bytearray(rows[i + 1:i + stride + 1])
        _unfilter(rows[i], row, previous, channels)
        previous = row
        if channels == 4:
            row = row.copy()
            del row[3::4]
        rgb.extend(row)
    return rgb


def options(roi, tolerance, max_ratio, width, height):
    check(type(tolerance) is int and 0 <= tolerance <= 255, 'tolerance 需要 0–255 整数。')
    check(type(max_ratio) in (float, int) and 0 <= max_ratio <= 1, 'max_ratio 需要 0–1 数值。')
    if roi is None:
        return [0, 0, width, height]
    check(isinstance(roi, list) and len(roi) == 4 and all(type(n) is int for n in roi), 'roi 为整数 [x,y,w,h]。')
    x, y, w, h = roi
    check(x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= width and y + h <= height, 'roi 超出图像范围或为空。')
    return roi


def compare(baseline, actual, diff, roi=None, tolerance=0, max_ratio=0):
    width, height, ref, ref_hash = image(baseline)
    w, h, sample, sample_hash = image(actual)
    check((width, height) == (w, h), '基线与截图尺寸不同，禁止缩放比对。')
    x, y, w, h = options(roi, tolerance, max_ratio, width, height)
    difference = bytearray(w * h * 3)
    changed = peak = total = 0
    for row in range(h):
        start = ((row + y) * width + x) * 3
        end = start + w * 3
        if ref[start:end] == sample[start:end]:
            continue
        dest = row * w * 3
        for i in range(start, end, 3):
            r = abs(ref[i] - sample[i])
            g = abs(ref[i + 1] - sample[i + 1])
            b = abs(ref[i + 2] - sample[i + 2])
            difference[dest], difference[dest + 1], difference[dest + 2] = r, g, b
            dest += 3
            error = max(r, g, b)
            changed += error > tolerance
            peak = max(peak, error)
            total += r + g + b
    pixels = w * h
    delta = png(w, h, difference)
    with safe(diff).open('xb') as output:
        output.write(delta)
    return dict(baseline=baseline.name, baseline_sha256=ref_hash, actual=actual.name, actual_sha256=sample_hash,
                diff=diff.name, diff_sha256=hashlib.sha256(delta).hexdigest(), width=width, height=height,
                roi=[x, y, w, h], tolerance=tolerance, max_ratio=max_ratio, changed_pixels=changed,
                pixels=pixels, changed_ratio=changed / pixels, max_error=peak, mean_abs_error=total / (pixels * 3),
                matched=changed / pixels <= max_ratio)
