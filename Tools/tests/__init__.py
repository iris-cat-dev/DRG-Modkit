"""Shared checks for the isolated SDK regression scenarios."""
import shutil

from core.engine import ROOT
from packaging.handoff import template_files


def copy_sdk(sdk):
    for source in template_files():
        rel = source.relative_to(ROOT)
        if rel.parts[0] in ('dist', 'docs', 'Source') or 'Source' in rel.parts or source.suffix == '.md':
            continue
        target = sdk / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)
