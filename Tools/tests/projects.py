"""Ensure author exports rebuild without the original media tree or private notes."""
from zipfile import ZipFile

from core.engine import read_json
from core.mod import sha256
from tests import require


def regression(sdk, run):
    (sdk / 'docs/Private.md').write_text('local-only', encoding='utf-8')
    with (sdk / 'docs/README.md').open('a', encoding='utf-8') as stream:
        stream.write('\nInline `<!-- modkit:local -->` example.\r\n<!-- modkit:local -->\ninternal-project-name\n')
    run('project-export', 'QAMedia', '--include', 'Saved/Modkit/Tests/Results.json', reject=True)
    run('project-export', 'QAMedia')
    output = sdk / 'dist/QAMedia-source.zip'
    digest = sha256(output)
    run('project-export', 'QAMedia', reject=True)
    require(sha256(output) == digest, '源码包被同名导出覆盖')
    with ZipFile(output) as archive:
        guide = archive.read('QAMedia/docs/README.md')
        require('QAMedia/docs/Private.md' not in archive.namelist() and
                b'Inline `<!-- modkit:local -->` example.' in guide and b'internal-project-name' not in guide and
                not any(name.startswith(('QAMedia/Saved/', 'QAMedia/dist/')) for name in archive.namelist()),
                '业务包包含本机笔记、运行数据或成品')
        archive.extractall(sdk / 'Restored')
    check = ('project-doctor', 'QAMedia', '--root', 'Restored', '--frozen')
    run(*check)
    project = sdk / 'Restored/QAMedia'
    config = read_json(project / 'Mods/QAMedia.json')
    sound = project / config['audio']
    require(project in sound.parents and sha256(sound) == sha256(sdk / 'short pulse.wav'), '移植后的媒体路径不正确')
    sound.write_bytes(b'damaged')
    run(*check, reject=True)
    require(sha256(output) == digest, '修改新工程影响了交接包')
