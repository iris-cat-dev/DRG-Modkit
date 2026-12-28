"""Lease one UE project per SDK and build mode, never copy an author's editable assets."""
from contextlib import contextmanager, ExitStack
import os
import shutil

from core.context import plain
from core.engine import CACHE, CONTENT, NATIVE, ROOT, SDK, UE_ROOT, lock_file, read_json
from core.mod import EXAMPLE_MODS, MEDIA, json_text, sha256
from packaging.handoff import require_template, safe_file, ue_files


def _prebuilt():
    # A cached runtime needs descriptors and Win64 modules, not SDK sources or tools.
    changed = []
    for src in ue_files(source=False):
        safe_file(src, SDK)
        dst = UE_ROOT
        for part in src.relative_to(SDK).parts:
            dst = plain(dst / part)
        if dst.exists() and dst.stat().st_nlink != 1:
            raise ValueError('工作区模块和配置不允许硬链接：' + str(dst))
        if not dst.is_file() or sha256(src) != sha256(dst):
            changed.append((src, dst))
    if changed:
        require_template()
        for src, dst in changed:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)


@contextmanager
def _mount(source):
    # Only a transient, one-way directory junction *in the cache*. Never follow it
    # during cleanup. A stale mount from an interrupted session must fail closed.
    link = UE_ROOT / source.name
    if os.path.lexists(str(link)):
        raise ValueError('工作区已有挂载或未知目录，请先检查：' + str(link))
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(source), str(link))
    else:
        link.symlink_to(source, target_is_directory=True)
    try:
        yield
    finally:
        if os.name == 'nt':
            link.rmdir()
        else:
            link.unlink()


@contextmanager
def _recipe():
    # A shared UE workspace has no Project.json. Expose only this author's recipe.
    folder = UE_ROOT / EXAMPLE_MODS
    plain(folder.parent).mkdir(exist_ok=True)
    folder.mkdir()
    file = folder / (ROOT.name + '.json')
    try:
        if (ROOT / 'Mod.json').is_file():
            data = read_json(ROOT / 'Mod.json')
            if not isinstance(data, dict):
                raise ValueError('Mod.json 必须是配方对象。')
            if data.get('generator') == 'media':
                for kind in MEDIA.keys() & data.keys():
                    if not isinstance(data[kind], str):
                        raise ValueError('媒体源必须是路径：' + kind)
                    data[kind] = (ROOT / data[kind]).as_posix()
            file.write_text(json_text(data), encoding='utf-8')
        yield
    finally:
        if file.is_file():
            file.unlink()
        folder.rmdir()


def _check_content(folder):
    for path in folder.iterdir():
        if plain(path).is_dir():
            _check_content(path)


@contextmanager
def workspace(force_compile):
    if force_compile and not NATIVE:
        raise ValueError('轻量工程只编译 Source/DRGModkitEditor 下的自定义生成器。公共 SDK 请从工具包根目录编译。')
    for path in (CACHE.parent, CACHE, UE_ROOT):
        plain(path).mkdir(exist_ok=True)
    with lock_file(CACHE / (UE_ROOT.name + '.lock')), ExitStack() as stack:
        if not NATIVE:
            if (ROOT / 'Source').exists():
                from core.native import sources
                sources(ROOT)
            _prebuilt()
        CONTENT.mkdir(exist_ok=True)
        _check_content(CONTENT)
        for name in ('Content', 'Saved', 'Inputs'):
            source = plain(ROOT / name)
            if source.is_dir():
                stack.enter_context(_mount(source))
            elif os.path.lexists(str(UE_ROOT / name)):
                raise ValueError('工作区有上次残留的挂载：' + str(UE_ROOT / name))
        stack.enter_context(_recipe())
        if NATIVE:
            from core.native import prepare
            prepare(UE_ROOT, force=force_compile)
        yield
