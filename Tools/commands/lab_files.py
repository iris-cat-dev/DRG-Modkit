"""One private lab per run. Keep the ownership ledger outside the mutable sandbox."""
from contextlib import contextmanager
import ctypes
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import uuid

from core.engine import WORK, read_json
from core.mod import DEVICE, json_text, manifest_path, sha256

EXE = 'FSD/Binaries/Win64/FSD-Win64-Shipping.exe'
STOCK = 'FSD/Content/Paks/FSD-WindowsNoEditor.pak'
INTEGRATED = 'FSD/Content/Paks/FSD-WindowsNoEditor_Mods.pak'


def now():
    return datetime.now(timezone.utc).isoformat()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def token(value):
    check(re.fullmatch('[A-Za-z0-9_][A-Za-z0-9_-]{0,39}', value) and not DEVICE.fullmatch(value),
          '实验/场次 ID 用 1–40 位英数字、下划线或非首位短横线，不能是设备名。')
    return value


def relative(name):
    parts = name.split('/')
    check(all(part not in ('', '.', '..') and not part.endswith((' ', '.')) and
              not re.search(r'[\\:*?"<>|\x00-\x1f]', part) and not PureWindowsPath(part).is_reserved()
              for part in parts), '不安全的实验路径：' + name)
    return name


def safe(path):
    # Python 3.7 Path.is_symlink() does not catch Windows junctions and volume mounts.
    for item in (*reversed(path.parents), path):
        if os.name == 'nt':
            attrs = ctypes.windll.kernel32.GetFileAttributesW(str(item))
            if attrs == -1:
                error = ctypes.GetLastError()
                if error in (2, 3):
                    break
                raise ctypes.WinError(error)
            check(not attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT, '实验路径含重解析点：' + str(item))
        else:
            check(not item.is_symlink(), '实验路径含链接：' + str(item))
            if not item.exists():
                break
    if path.is_file():
        check(path.stat().st_nlink == 1, '实验文件不能共享硬链接：' + str(path))
    return path


def files(root, skip_saved=False):
    for item in safe(root).iterdir():
        if skip_saved and item.name.lower() == 'saved':
            continue
        if safe(item).is_dir():
            yield from files(item, skip_saved)
        else:
            check(item.is_file(), '不是普通文件：' + str(item))
            yield item


def identity(path):
    meta = safe(path).stat()
    return [meta.st_dev, meta.st_ino]


def fingerprint(path):
    return {'identity': identity(path), 'sha256': sha256(path)}


def copy_new(source, target):
    safe(target).parent.mkdir(parents=True, exist_ok=True)
    with safe(source).open('rb') as src, target.open('xb') as dest:
        shutil.copyfileobj(src, dest, 1024 * 1024)


def digest(data):
    return hashlib.sha256(json_text(data).encode('utf-8')).hexdigest()


def write_json(path, data):
    tmp = safe(path).with_name(uuid.uuid4().hex + '.tmp')
    with tmp.open('x', encoding='utf-8') as out:
        out.write(json_text(data))
    tmp.replace(path)


class Run:
    def __init__(self, mod, run_id):
        manifest_path(mod)
        self.root = WORK / 'Lab' / mod / token(run_id)
        self.index = WORK / 'LabIndex' / mod / (run_id + '.json')
        self.game = self.root / 'Game'
        self.data = self.root / 'MintCat'
        self.input = self.root / 'Input' / (mod + '.pak')
        self.report = self.root / 'Report.json'

    def save(self):
        write_json(self.index, {'record': self.state, 'sha256': digest(self.state)})

    def load(self):
        entry = read_json(safe(self.index))
        state = entry['record']
        check(digest(state) == entry['sha256'] and state['root'] == str(self.root) and
              state['owner'] == identity(self.root), '实验登记损坏或不是原目录。')
        self.state = state
        return state

    def owned(self, name, retired=False):
        check(relative(name).startswith(('Game/', 'Input/')), '不属于副本或登记输入：' + name)
        return safe((self.root / 'Retired' if retired else self.root) / name)

    def verify(self):
        state = self.state
        check(not state.get('moving'), '清理/还原被中断，先用原命令 --apply 续做。')
        for name, expected in state['owned'].items():
            path = self.owned(name, state['cleaned'])
            check(fingerprint(path) == expected, '实验文件已变更：' + str(path))

    def copy(self, source, name):
        path = self.owned(name)
        copy_new(source, path)
        self.state['owned'][name] = fingerprint(path)

    def move(self, clean, apply):
        state = self.state
        check(not state.get('purging') and not state['purged'], '已开始不可逆释放副本，无法还原。')
        check(state['cleaned'] != clean, '该实验已清理或无需还原。')
        check(not state['pid'] or state['exited_at'], '尚未记录本次进程退出，不能清理。')
        check(not state.get('apply_pending'), '安装任务尚未核实完成，请先续查 lab-deploy。')
        action = 'clean' if clean else 'restore'
        check(state.get('moving', action) == action, '上次移动未完成，请先续做原命令。')
        moves = []
        for name, expected in state['owned'].items():
            src, dst = self.owned(name, not clean), self.owned(name, clean)
            if state.get('moving') and not src.exists() and dst.is_file() and fingerprint(dst) == expected:
                continue
            check(not dst.exists() and fingerprint(src) == expected, '文件被替换、变更或目标已占用：' + name)
            moves.append((src, dst, expected))
            print(src, '->', dst)
        if not apply:
            print('预览：{} 个文件；使用 --apply 执行。保留未登记文件、取证和 MintCat 数据。'.format(len(moves)))
            return
        state['moving'] = action
        self.save()
        for src, dst, expected in moves:
            safe(dst).parent.mkdir(parents=True, exist_ok=True)
            check(not safe(dst).exists() and fingerprint(src) == expected, '移动前文件已变化：' + str(src))
            src.rename(dst)  # Windows same-volume rename; never replace an existing destination.
        state['cleaned'] = clean
        del state['moving']
        self.save()

    def purge(self, apply):
        state = self.state
        check(state['cleaned'] and not state.get('moving') and not state['purged'] and state['stock'],
              '仅可释放已 clean 且尚未释放的原版副本。')
        # A frozen list from the copy step, not a walk of Retired or of the game installation.
        candidates = set(state['stock']) - {EXE} - set(state['deployed_files'])
        pending = []
        for name, expected in state['owned'].items():
            path = self.owned(name, True)
            discard = name.startswith('Game/') and name[5:] in candidates
            if discard and state.get('purging') and not path.exists():
                continue
            check(fingerprint(path) == expected, '文件被替换或变更：' + name)
            if discard:
                pending.append((path, expected))
                print('永久释放', path)
        print('{} 个文件，共 {} 字节；执行后不可 restore。'.format(
            len(pending), sum(path.stat().st_size for path, _ in pending)))
        if not apply:
            print('仅预览，--apply 才会执行。')
            return
        state['purging'] = True
        self.save()
        for path, expected in pending:
            check(fingerprint(path) == expected, '删除前文件已变化：' + str(path))
            path.unlink()
        del state['purging']
        state['purged'] = True
        self.save()


@contextmanager
def file_lock(lock, wait=True):
    safe(lock).parent.mkdir(parents=True, exist_ok=True)
    with lock.open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


@contextmanager
def locked(mod, run_id, create=False):
    run = Run(mod, run_id)
    with file_lock(run.index.with_suffix('.lock')):
        if create:
            check(not run.index.exists(), '已有同名实验登记。')
            safe(run.root).mkdir(parents=True)
        else:
            run.load()
        yield run


def stock_files(source):
    check(source.is_absolute() and WORK not in source.parents and source not in WORK.parents and source != WORK,
          '源必须是工程工作区外独立的游戏安装根目录。')
    for name in (EXE, STOCK):
        check(safe(source / name).is_file() and (source / name).stat().st_size, '缺少 Steam 游戏文件：' + name)
    paths = []
    for base in ('FSD', 'Engine'):
        for path in files(source / base, skip_saved=True):
            name = relative(path.relative_to(source).as_posix())
            if name.lower().startswith('fsd/content/paks/') and path.suffix.lower() == '.pak':
                check(name.lower() == STOCK.lower(), '请提供无整合包的干净原版：' + name)
            if name.lower().startswith('fsd/binaries/win64/'):
                check(path.name.lower() not in ('x3daudio1_7.dll', 'ue4ss.dll', 'dwmapi.dll') and
                      '/ue4ss/' not in name.lower(), '源含额外加载器：' + name)
            paths.append(name)
    if safe(source / 'FSD.exe').is_file():
        paths.append('FSD.exe')
    return paths
