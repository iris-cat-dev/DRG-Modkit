"""PAK layout and repak operations shared by readers and publishers."""
import subprocess

from core.engine import REPAK, ROOT

MOUNT = 'FSD/Content/'
REQUIRED = ('.uasset', '.uexp')
OPTIONAL = ('.ubulk', '.m.ubulk', '.uptnl')


def repak(action, *args):
    result = subprocess.run([str(REPAK), action, *map(str, args)], cwd=str(ROOT), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, encoding='utf-8', errors='replace')
    if result.returncode:
        raise RuntimeError('repak {}: {}'.format(action, result.stderr.strip() or result.stdout.strip()))
    return result.stdout.splitlines()
