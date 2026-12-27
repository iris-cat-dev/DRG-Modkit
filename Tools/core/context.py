"""Select the author tree before importing modules that bind paths at import time."""
import json
import os
from pathlib import Path
import re
import tempfile

SDK = Path(__file__).resolve().parents[2]
VERSION = '2.0.0'
PROJECTS = SDK.parent / 'DRG-Projects'
ROOT = SDK
RECORD = None


def plain(path):
    try:
        stat = path.lstat()
    except FileNotFoundError:
        return path
    if getattr(stat, 'st_file_attributes', 0) & 0x400 or path.is_symlink():
        raise ValueError('工程路径不能使用链接或目录联接：' + str(path))
    return path


def select(argv):
    global ROOT, RECORD
    if argv[1:2] == ['--project']:
        if len(argv) < 3:
            raise ValueError('--project 需要 Project.json 所在目录。')
        candidate = Path(argv[2]).absolute()
        for item in (*reversed(candidate.parents), candidate):
            plain(item)
        ROOT = candidate.resolve(strict=True)
        del argv[1:3]
    marker = plain(ROOT / 'Project.json')
    if ROOT == SDK and not marker.exists():
        return
    record = json.loads(marker.read_text(encoding='utf-8-sig'))
    if (not isinstance(record, dict) or record.get('format') not in (1, 2) or
            record.get('id') != ROOT.name or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,39}', ROOT.name)):
        raise ValueError('业务工程标记或目录名不匹配：' + str(ROOT))
    if record['format'] == 2:
        if ROOT == SDK or SDK in ROOT.parents or ROOT in SDK.parents:
            raise ValueError('轻量工程必须与 SDK 分开存放。')
        for rel in ('Mod.json', 'Source', 'Source/DRGModkitEditor', 'DRGModkit.uplugin',
                    'Content', 'Saved', 'Saved/Modkit', 'dist'):
            plain(ROOT / rel)
        if argv[1:2] != ['project-upgrade']:
            check_version(record)
    RECORD = record


def check_version(record):
    if record.get('engine') != '4.27.2' or record.get('sdk') != VERSION:
        raise ValueError('工程要求 Modkit {} / UE {}，当前为 {} / UE 4.27.2。用 DRG_MODKIT 指向匹配的 SDK，'
                         '或从目标 SDK 执行 project-upgrade。'.format(record.get('sdk'), record.get('engine'), VERSION))


def launcher(folder=None):
    # Never put a workstation-specific locator in an exported launcher.
    location = r'%~dp0..\..\DRG-Modkit'
    if folder is not None:
        try:
            relative = os.path.relpath(str(SDK), str(folder))
        except ValueError:  # Another drive.
            relative = str(SDK)
        if relative.isascii():
            location = ('' if os.path.isabs(relative) else '%~dp0') + relative.replace('%', '%%')
    lines = ['@echo off', 'setlocal DisableDelayedExpansion', 'set "kit=' + location + '"',
             'if defined DRG_MODKIT set "kit=%DRG_MODKIT%"',
             'if not exist "%kit%\\Tools\\modkit.py" (',
             '  echo Set DRG_MODKIT to the matching SDK directory. 1>&2', '  exit /b 1', ')',
             '"%kit%\\modkit.cmd" --project "%~dp0." %*']
    return ('\r\n'.join(lines) + '\r\n').encode('ascii')


def save_record():
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        marker = Path(tmp) / 'Project.json'
        marker.write_text(json.dumps(RECORD, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        marker.replace(ROOT / marker.name)


def upgrade():
    from core.engine import LIGHT, exclusive
    from core.mod import Mod, sha256
    if not LIGHT or RECORD.get('engine') != '4.27.2':
        raise ValueError('project-upgrade 仅切换 UE 4.27.2 轻量工程，请先用 project-migrate 迁移旧工程。')
    with exclusive(), tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        if not RECORD.get('empty') or (ROOT / 'Mod.json').exists():
            Mod(ROOT.name)
        cmd = plain(ROOT / 'modkit.cmd')
        if sha256(cmd) != RECORD['files'].get(cmd.name):
            raise ValueError('启动脚本已手改，拒绝覆盖：' + str(cmd))
        staged = Path(tmp) / cmd.name
        staged.write_bytes(launcher(ROOT))
        old = RECORD['sdk']
        RECORD.update(sdk=VERSION)
        RECORD['files'][cmd.name] = sha256(staged)
        original = cmd.read_bytes()
        staged.replace(cmd)
        try:
            save_record()
        except BaseException:
            cmd.write_bytes(original)
            raise
        print('SDK {} → {}：{}'.format(old, VERSION, SDK))
