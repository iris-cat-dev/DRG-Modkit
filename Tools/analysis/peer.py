"""Compare DRGPeer UE4.27 SaveGame slots without loading untrusted UObject data."""
from io import BytesIO
from pathlib import Path
import re
import struct


_FIELDS = {'PeerSide': 'StrProperty', 'PeerPackets': 'StrProperty',
           'PeerLocalRole': 'IntProperty', 'PeerRemoteRole': 'IntProperty'}
_PACKET = re.compile(r'([0-9A-F]{32}):([1-8]):([0-9A-F]{32});')


def _record(path, mod_id):
    # FSaveGameHeader, then tagged properties via FObjectAndNameAsStringProxyArchive.
    # No magic-string scanning: a marker in a different class/field is not evidence.
    with Path(path).open('rb') as source:
        raw = source.read(65537)
    if len(raw) > 65536:
        raise ValueError('联机自检存档过大')
    stream = BytesIO(raw)

    def take(size):
        if size < 0 or size > len(raw) - stream.tell():
            raise ValueError('联机自检存档截断或长度无效')
        return stream.read(size)

    def integer():
        return int.from_bytes(take(4), 'little', signed=True)

    def string():
        count = integer()
        if not count:
            return ''
        text = take(count).decode('ascii') if count > 0 else take(-2 * count).decode('utf-16-le')
        if not text.endswith('\x00') or '\x00' in text[:-1]:
            raise ValueError('存档含无效 FString')
        return text[:-1]

    if take(4) != b'GVAS' or integer() != 2 or integer() != 522:
        raise ValueError('不是 UE 4.27 SaveGame')
    major, minor, _, _ = struct.unpack('<HHHI', take(10))
    string()  # Engine branch
    if (major, minor) != (4, 27) or integer() != 3:
        raise ValueError('不是 UE 4.27 自定义版本表')
    take(20 * integer())  # optimized custom versions: FGuid + int32 per row
    if string() != '/Game/{}/SG_PeerRecord.SG_PeerRecord_C'.format(mod_id):
        raise ValueError('联机自检蓝图或 Mod ID 不匹配')
    fields = {}
    while True:
        name = string()
        if name == 'None':
            break
        if name not in _FIELDS or name in fields or string() != _FIELDS[name]:
            raise ValueError('存档字段名、类型或唯一性错误：' + name)
        size, index = integer(), integer()
        guid_flag = take(1)
        if index != 0 or guid_flag not in (b'\x00', b'\x01'):
            raise ValueError('存档字段索引或 GUID 标志无效：' + name)
        if guid_flag == b'\x01':
            take(16)
        start = stream.tell()
        fields[name] = integer() if _FIELDS[name] == 'IntProperty' else string()
        if stream.tell() - start != size:
            raise ValueError('存档字段长度错误：' + name)
    if fields.keys() != _FIELDS.keys() or integer() != 0 or stream.read(1):
        raise ValueError('联机自检存档缺少字段或尾部无效')
    return fields


def _samples(path, mod_id, side):
    fields = _record(path, mod_id)
    # ENetRole: ROLE_SimulatedProxy=1, ROLE_Authority=3. A locally spawned
    # client actor may be Authority, but is not a replicated simulated proxy.
    roles = fields['PeerLocalRole'], fields['PeerRemoteRole']
    if fields['PeerSide'] != side or roles != ((3, 1) if side == 'Host' else (1, 3)):
        raise ValueError('{} 的端别或网络角色不符：{} {}'.format(side, fields['PeerSide'], roles))
    packets = fields['PeerPackets']
    session = None
    samples = {}
    for offset in range(0, len(packets), 68):
        match = _PACKET.fullmatch(packets[offset:offset + 68])
        if not match:
            raise ValueError(side + ' 的单包格式无效')
        token, seq, value = match.groups()
        seq = int(seq)
        if not session:
            session = token
        if token != session or not int(token, 16) or not int(value, 16) or value == token:
            raise ValueError(side + ' 混用了场次或含无效 GUID')
        if seq in samples or value in samples.values():
            raise ValueError(side + ' 重复记录同一序号或值')
        samples[seq] = value
    if len(samples) < 3 or (side == 'Client' and len(samples) != 3):
        raise ValueError(side + ' 应记录至少三个不同包，客机收满三个即停止')
    if side == 'Host' and list(samples) != list(range(1, len(samples) + 1)):
        raise ValueError('房主记录必须从序号 1 连续发布')
    return session, samples


def compare_peer(host: Path, client: Path, mod_id: str) -> dict:
    """Require three distinct single-packet observations; allow loss and a late 8→1 wrap."""
    try:
        session, sent = _samples(host, mod_id, 'Host')
        other, received = _samples(client, mod_id, 'Client')
    except OSError as exc:
        raise ValueError('无法读取联机自检存档：{}'.format(exc)) from exc
    if session != other:
        raise ValueError('房主与客机来自不同场次')
    if any(sent.get(seq) != value for seq, value in received.items()):
        raise ValueError('客机接收的序号或随机值与房主发布记录不符')
    sequence = list(received)
    return {'mod_id': mod_id, 'session': session, 'samples': len(sequence),
            'first': sequence[0], 'last': sequence[-1], 'sequences': sequence,
            'values': list(received.values()), 'host_samples': len(sent)}
