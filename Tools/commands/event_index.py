"""Search the public event reference in the selected SDK, without UE or a retail install."""
from core.engine import SDK


REFERENCE = 'docs/reference/游戏事件索引.md'


def register(commands):
    parser = commands.add_parser('events', help='查游戏事件、统计口径、权限及证据；省略关键词列目录')
    parser.add_argument('query', nargs='?', default='', help='中文、英文或类/成员名，如 救援、mining、OnMatchEnded')
    parser.set_defaults(handler=_show)


def entries(query):
    # Each H3 is a card. Index names, signatures and object paths, not incidental counterexamples.
    text = (SDK / REFERENCE).read_text(encoding='utf-8-sig')
    words = query.casefold().replace('::', '.').split()
    for card in text.split('\n### ')[1:]:
        keys = card.partition('\n- 触发：')[0].casefold().replace('::', '.')
        if all(word in keys for word in words):
            yield card.strip() if words else card.split('\n', 1)[0]


def _show(args):
    hits = list(entries(args.query))
    if not hits:
        raise ValueError('未匹配到游戏事件：{}。用 modkit.cmd events 列目录，或用 sdk 搜索原始声明。'.format(args.query))
    print(('\n\n' if args.query.strip() else '\n').join(hits))
    print('匹配 {} 条。证据范围与场次登记：{}'.format(len(hits), REFERENCE))
