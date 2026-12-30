"""Release a real cooked QAData PAK and recover an isolated, immutable copy."""
import hashlib
import struct
from zipfile import ZipFile
import zlib

from core.engine import read_json
from core.mod import json_text, sha256
from tests import require


def _png(color):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    header = struct.pack('>IIBBBBB', 16, 9, 8, 2, 0, 0, 0)
    raster = zlib.compress((b'\0' + color * 16) * 9)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', raster) + chunk(b'IEND', b'')


def regression(sdk, run):
    name = 'QAData'
    version = '0.10.0'
    selected = (name, '--version', version)
    run('release-prepare', name, '--version', 'V11', reject=True)
    run('release-prepare', name, '--version', '../1.0.0', reject=True)
    run('release-prepare', name, '--version', '0.9.0', '--dependency', '201')
    run('release-check', name)
    run('release-check', name, '--preflight', reject=True)
    (sdk / 'cover.png').write_bytes(_png(b'\x10\x44\x01'))
    (sdk / 'gallery 1.png').write_bytes(_png(b'\x00\x31\xff'))
    (sdk / 'changes.txt').write_text('更新说明', encoding='utf-8')
    summary = '回归验收'
    prepare = ('release-prepare', *selected, '--cover', 'cover.png', '--screenshot', 'gallery 1.png',
               '--modio-id', '101', '--summary', summary, '--dependency', '202', '--changelog', 'changes.txt')
    run(*prepare, '--dependency', '202', reject=True)
    run(*prepare)
    run(*prepare, reject=True)
    release = sdk / 'Releases' / name / version
    upload = release / 'QAData-0.10.0.zip'
    pak = sdk / 'dist/QAData.pak'
    with ZipFile(upload) as archive:
        require(archive.namelist() == [pak.name] and archive.read(pak.name) == pak.read_bytes(), '玩家包混入非 PAK 文件')
    changes = (release / 'Changelog.md').read_text(encoding='utf-8')
    require(all(s in changes for s in ('更新说明', '0.9.0', '201', '202')), '未比较上一版本的依赖变更')
    require(read_json(release / 'Dependencies.json')['declarations'] == ['QAMedia/SW_Audio'], '外部声明丢失')
    index = release / 'Release.json'
    pin = sha256(index)
    run('release-check', name, '--preflight', '--sha256', pin)
    run('release-check', name, '--sha256', '0' * 64, reject=True)
    page = {'id': 101, 'summary': summary, 'has_dependencies': True,
            'modfile': {'version': version, 'mod_id': 101, 'filehash': {'md5': hashlib.md5(upload.read_bytes()).hexdigest()}},
            'media': {'images': [{'filename': 'gallery 1.png'}]}, 'logo': {'filename': 'cover.png'}}
    check = ('release-check', name, '--modio', 'page.json', '--modio-dependencies', 'deps.json', '--modio-media', str(release))
    (sdk / 'deps.json').write_text(json_text({'data': [{'mod_id': 202}], 'result_total': 1}), encoding='utf-8')
    for update in ({'summary': 'Different'}, {'modfile': {'version': 'V11'}},
                   {'media': {'images': [{'filename': 'other.png'}]}}, {'logo': {'filename': 'cover.png', 'sha256': '0' * 64}}, {}):
        (sdk / 'page.json').write_text(json_text(dict(page, **update)), encoding='utf-8')
        run(*check, reject=bool(update))
    (sdk / 'deps.json').write_text(json_text({'data': [{'mod_id': 201}]}), encoding='utf-8')
    run(*check, reject=True)
    run('release-archive', name, '--sha256', pin)
    run('release-archive', *selected, reject=True)
    run('release-check', *selected, '--archived', '--sha256', pin)
    record = {'game_id': 2475, 'mod_id': 101, 'url': 'https://mod.io/g/drg/m/qa-data',
              'version': version, 'active_file_id': 31, 'previous_file_id': 29, 'file_live': True,
              'public_tags': ['Cosmetic'], 'scan': 'No virus detected', 'public_release_notes_match': True,
              'observed_at': '2026-02-01T10:15:32.044Z', 'private_field': 'not-for-export',
              'download': {'status': 200, 'size': upload.stat().st_size, 'sha256': sha256(upload)}}
    received = ('release-receipt', *selected, '--sha256', pin, '--observed', 'observed.json',
                '--previous-file-id', '29', '--expect-tag', 'Cosmetic')
    for change in ({'game_id': 1}, {'mod_id': 102}, {'previous_file_id': 28}, {'active_file_id': 29},
                   {'file_live': False}, {'scan': 'Scanning'}, {'public_tags': []}, {'public_release_notes_match': False},
                   {'download': dict(record['download'], sha256='0' * 64)}):
        (sdk / 'observed.json').write_text(json_text(dict(record, **change)), encoding='utf-8')
        run(*received, reject=True)
    (sdk / 'observed.json').write_text(json_text(record), encoding='utf-8')
    run(*received, '--download', str(upload), reject=True)
    downloaded = sdk / 'Downloaded.zip'
    downloaded.write_bytes(upload.read_bytes())
    run(*received, '--out', 'checked.json', '--download', str(downloaded))
    checked = read_json(sdk / 'checked.json')
    require(checked['pak_sha256'] == sha256(pak) and checked['download_rehashed'] and
            'not-for-export' not in json_text(checked), '核验摘要未绑定 PAK 或泄露原始页面字段')
    with ZipFile(upload, 'w') as bad:
        bad.writestr(pak.name, bytes(pak.stat().st_size))
    downloaded.write_bytes(upload.read_bytes())
    run(*received, '--download', str(downloaded), reject=True)
    altered = read_json(index)
    altered[upload.name] = sha256(upload)
    index.write_text(json_text(altered), encoding='utf-8')
    run('release-check', name, reject=True)
    restore = ('release-rollback', *selected, '--sha256', pin)
    run(*restore, '--item', '../QAData.pak', reject=True)
    run(*restore, '--out', '../outside', reject=True)
    run(*restore, '--item', 'cover')
    run(*restore, '--item', 'Screenshots/gallery 1.png', '--out', 'one')
    run(*restore, '--item', 'dependencies')
    run(*restore, '--item', 'files')
    run(*restore)
    run(*restore, reject=True)
    restored = sdk / 'ReleaseRestores' / name / version
    require(sha256(restored / 'all/Release.json') == pin and sha256(restored / 'files/QAData.pak') == sha256(pak),
            '整版恢复或版本文件恢复失败')
    require(sha256(restored / 'one/Screenshots/gallery 1.png') == sha256(sdk / 'gallery 1.png') and
            list((restored / 'cover').rglob('*.*')) == [restored / 'cover/Cover/cover.png'] and
            list((restored / 'dependencies').iterdir()) == [restored / 'dependencies/Dependencies.json'], '单项恢复越界')
    backup = sdk / 'ReleaseBackups' / name / version
    (backup / 'Changelog.md').write_text('tampered', encoding='utf-8')
    run(*restore, '--out', 'bad', reject=True)
    require(not (restored / 'bad').exists(), '备份损坏仍写入恢复目录')
    # Leave the shared QA fixture intact for subsequent scenarios.
    for path in (upload, index, backup / 'Changelog.md'):
        path.write_bytes((restored / 'all' / path.name).read_bytes())
