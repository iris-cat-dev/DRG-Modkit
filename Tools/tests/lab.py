"""Exercise the file-only lab against an actual built QAEntry package. No retail game or daemon."""
import os
import stat

from commands.lab_files import EXE, STOCK
from core.engine import read_json
from core.mod import sha256
from tests import require


def regression(sdk, run):
    args = ('QAEntry', 'Offline-01')
    work = sdk / 'Saved/Modkit'
    root = work / 'Lab' / args[0] / args[1]
    index = work / 'LabIndex' / args[0] / (args[1] + '.json')
    pak = root / 'Input/QAEntry.pak'
    original = sdk / 'dist/QAEntry.pak'
    retired = root / 'Retired/Input/QAEntry.pak'
    run('lab-create', args[0], '../outside', reject=True)
    run('lab-create', args[0], 'CON', reject=True)
    run('lab-create', *args)
    run('lab-create', *args, reject=True)
    run('lab-report', *args)
    report = read_json(root / 'Report.json')
    require(report['pak_sha256'] == sha256(original) == sha256(pak) and not report['deployed'] and
            not report['launched'] and not report['evidence'], '离线实验不应出现零售证据')
    run('lab-deploy', *args, '--mintcat', 'missing.exe', reject=True)
    run('lab-launch', *args, reject=True)
    run('lab-capture', *args, '--logs-only', reject=True)
    note = root / 'Input/keep.txt'
    note.write_bytes(b'unregistered')
    run('lab-clean', *args)
    require(pak.is_file() and not retired.exists(), '预览不应移动文件')
    before = index.read_bytes()
    index.write_bytes(before.replace(b'Input/QAEntry.pak', b'../outside.pak'))
    run('lab-clean', *args, '--apply', reject=True)
    index.write_bytes(before)
    alias = sdk / 'outside.pak'
    os.link(pak, alias)
    run('lab-clean', *args, '--apply', reject=True)
    alias.unlink()
    pak.write_bytes(b'modified')
    run('lab-report', *args, reject=True)
    run('lab-clean', *args, '--apply', reject=True)
    require(pak.read_bytes() == b'modified' and (root / 'Input/QAEntry.json').exists(), '变更时不能部分移动')
    pak.write_bytes(original.read_bytes())
    run('lab-clean', *args, '--apply')
    run('lab-report', *args)
    require(not pak.exists() and sha256(retired) == sha256(original) and note.read_bytes() == b'unregistered'
            and read_json(root / 'Report.json')['cleaned'], '清理未隔离登记文件或误动其他内容')
    pak.write_bytes(b'foreign')
    run('lab-restore', *args, '--apply', reject=True)
    require(pak.read_bytes() == b'foreign' and retired.is_file(), '还原不得覆盖现有文件')
    pak.unlink()
    run('lab-restore', *args, '--apply')
    require(sha256(pak) == sha256(original) and not retired.exists() and note.is_file(), '清理不可回滚')
    run('lab-purge', *args, '--apply', reject=True)

    # Inert filesystem fixture, never passed to launch/deploy. Exercise copy exclusions and purge.
    args = ('QAEntry', 'FileOwnership')
    source = sdk / 'CopySource'
    for name in (EXE, STOCK, 'Engine/readonly.bin', 'FSD/Saved/SaveGames/private.sav'):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
    root = work / 'Lab' / args[0] / args[1]
    run('lab-create', *args, '--source', str(source), '--game-version', 'files-only')
    require(not (root / 'Game/FSD/Saved').exists(), '不应复制原版存档')
    run('lab-purge', *args, '--apply', reject=True)
    run('lab-clean', *args, '--apply')
    game = root / 'Retired/Game'
    stock = game / STOCK
    note = stock.with_name('foreign.txt')
    note.write_bytes(b'unregistered')
    run('lab-purge', *args)
    require(stock.is_file(), '预览不应删除原版副本')
    stock.write_bytes(b'foreign')
    run('lab-purge', *args, '--apply', reject=True)
    stock.write_bytes((source / STOCK).read_bytes())
    if os.name == 'nt':
        last = game / 'Engine/readonly.bin'
        last.chmod(stat.S_IREAD)
        try:
            run('lab-purge', *args, '--apply', reject=True)
            require(not stock.exists() and last.is_file(), '未覆盖部分释放场景')
            run('lab-restore', *args, '--apply', reject=True)
        finally:
            last.chmod(stat.S_IWRITE)
    run('lab-purge', *args, '--apply')
    run('lab-restore', *args, '--apply', reject=True)
    run('lab-report', *args)
    require(not stock.exists() and (source / STOCK).is_file() and (game / EXE).is_file() and
            (root / 'Retired/Input/QAEntry.pak').is_file() and note.read_bytes() == b'unregistered' and
            read_json(root / 'Report.json')['purged'], '释放范围或审计证据错误')
