"""Search public DRG articles. Search hints never select a mod target."""
import html
import json
import re
from http.client import HTTPException
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


# Expand a player's shorthand to a search term, not a game class or package.
HINTS = {
    '喷子': ('霰弹枪', 'Shotgun'),
    '散弹枪': ('霰弹枪', 'Shotgun'),
    '霰弹枪': ('霰弹枪', 'Shotgun'),
    '疣猪': ('疣猪', 'Warthog'),
    '钩爪': ('抓钩', 'Grappling Hook'),
    '勾爪': ('抓钩', 'Grappling Hook'),
    '抓钩': ('抓钩', 'Grappling Hook'),
    '无畏': ('无畏', 'Dreadnought'),
    '超频': ('超频', 'Overclock'),
}


def search(query, language):
    query = query.strip()
    if not query:
        raise ValueError('请提供公开的游戏关键词，不要提交完整需求或私人信息。')
    lang = language or ('zh' if re.search(r'[\u3400-\u9fff]', query) else 'en')
    zh = lang == 'zh'
    site = 'https://wiki.biligame.com/drg/' if zh else 'https://deeprockgalactic.wiki.gg/'
    term = HINTS[query][0 if zh else 1] if query in HINTS else query
    params = urlencode({'action': 'query', 'format': 'json', 'formatversion': 2, 'list': 'search',
                        'srnamespace': 0, 'srlimit': 5, 'srprop': 'snippet|timestamp', 'srsearch': term})
    request = Request(site + 'api.php?' + params, headers={'User-Agent': 'DRG-Modkit/1.0 (MediaWiki search; local dev tool)'})
    print('{}：{} → {}（候选，需核实）'.format('中文 BWIKI' if zh else '英文 DRG Wiki', query, term), flush=True)
    try:
        with urlopen(request, timeout=12) as response:
            data = json.load(response)
        if 'error' in data:
            raise RuntimeError(data['error'].get('info', 'MediaWiki 查询失败'))
        hits = data['query']['search']
    except (OSError, HTTPException, ValueError, KeyError, TypeError, RuntimeError) as error:
        raise RuntimeError('Wiki 查询失败：{}。可在 {} 手动搜索，不能当成没有结果。'.format(error, site)) from error
    if not hits:
        print('无匹配。换用职业、动作或另一语言的关键词，向玩家核实，不要猜测。')
    for item in hits:
        slug = quote(item['title'].replace(' ', '_'), safe=':')
        link = site + ('' if zh else 'wiki/') + slug
        snippet = html.unescape(re.sub(r'<[^>]+>', '', item['snippet']))
        print('{}（页面编辑 {}）\n{}\n{}\n'.format(item['title'], item['timestamp'][:10], link, ' '.join(snippet.split())))
