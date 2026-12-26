"""Local skill and SDK lookups without starting Unreal Editor."""
import re

from core.engine import ROOT


def skills(name):
    found = False
    paths = (ROOT / '.agents/skills').glob('drg-*/SKILL.md')
    for path in sorted(paths, key=lambda p: (p.parent.name != 'drg-requirements', p.parent.name)):
        if name and path.parent.name != name:
            continue
        text = path.read_text(encoding='utf-8-sig')
        header = re.match(r'---\nname: ([a-z0-9-]+)\ndescription: (.+)\n---\n', text)
        if not header or path.parent.name != header.group(1):
            raise ValueError('技能元数据错误：' + str(path))
        found = True
        print(text if name else '{}  {}'.format(*header.groups()))
    if not found:
        raise ValueError('找不到技能。运行 modkit.cmd skills 查看列表。')


def lookup(query):
    # SDK headers are the authoritative local signatures, not implementations.
    term = query.casefold()
    hits = []
    for module in ('FSD', 'FSDEngine'):
        for path in (ROOT / 'Source' / module / 'Public').rglob('*.h'):
            lines = path.read_text(encoding='utf-8-sig', errors='replace').splitlines()
            for i, line in enumerate(lines):
                if term not in line.casefold() or line.startswith('#'):
                    continue
                prev = lines[i-1].strip() if i else ''
                tag = prev + ' ' if prev.startswith(('UFUNCTION(', 'UPROPERTY(', 'UCLASS(', 'USTRUCT(')) else ''
                rank = 0 if term == path.stem.casefold() else 1 if tag else 2
                hits.append((rank, path.relative_to(ROOT).as_posix(), i+1, tag + line.strip()))
    for _, path, number, line in sorted(hits)[:60]:
        print('{}:{}  {}'.format(path, number, line))
    print('匹配 {} 行（最多显示 60）。声明不代表零售行为。'.format(len(hits)))
