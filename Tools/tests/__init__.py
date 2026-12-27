"""Shared checks for the isolated SDK regression scenarios."""
import shutil

from core.engine import ROOT
from packaging.handoff import public_bytes, template_files


def copy_sdk(sdk, full=False):
    for source in template_files():
        rel = source.relative_to(ROOT)
        if rel.parts[0] == 'dist' or (not full and ('Source' in rel.parts or source.suffix == '.md')):
            continue
        target = sdk / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix == '.md':
            target.write_bytes(public_bytes(source))
        else:
            shutil.copyfile(source, target)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)
