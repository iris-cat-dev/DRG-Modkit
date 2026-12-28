"""Run two local UE game processes with the same generated blueprints; no Steam or retail data."""
from datetime import datetime
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

from analysis.peer import compare_peer
from core.engine import CONTENT, commandlet, editor_binary
from core.mod import EXAMPLE_MODS, json_text, sha256
from tests import copy_sdk


def exercise(project, mod, evidence):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    children = []
    saves = project.parent / 'Saved/SaveGames'
    host, client = [saves / ('DRGPeer_{}_{}.sav'.format(mod.name, role)) for role in ('Host', 'Client')]

    def launch(role, url, *flags):
        args = [str(editor_binary()), str(project), url, '-game', '-multihome=127.0.0.1', '-nosteam',
                '-unattended', '-nosound', '-nop4', '-nullrhi', '-nosplash', '-UTF8Output', '-forcelogflush', '-DDCNoSaveBoot',
                '-ExecCmds=t.MaxFPS 40', '-abslog=' + (evidence / (role + '.log')).as_posix(), *flags]
        proc = subprocess.Popen(args, cwd=str(project.parent), stdout=subprocess.DEVNULL)
        children.append((role, proc))

    try:
        mode = '/Game/{}/BP_PeerMode.BP_PeerMode_C'.format(mod.name)
        launch('Host', '/Engine/Maps/Entry?game=' + mode + '?listen', '-port=' + str(port))
        deadline = time.monotonic() + 90
        reason = '房主没有产生探针记录'
        while time.monotonic() < deadline:
            for role, proc in children:
                if proc.poll() is not None:
                    raise RuntimeError('{} 提前退出，代码 {}，查看 {}'.format(role, proc.returncode, evidence))
            if len(children) == 1 and host.is_file():
                # Join only after the beacon has transmitted. A client must catch subsequent updates.
                launch('Client', '127.0.0.1:' + str(port))
                reason = '客机没有产生探针记录'
            elif client.is_file():
                try:
                    compare_peer(host, client, mod.name)
                except ValueError as error:
                    # A slot may be open or contain fewer than three samples during the run.
                    reason = str(error)
                else:
                    break
            time.sleep(0.25)
        else:
            raise RuntimeError('SDK 双端验证超时：{}，查看 {}'.format(reason, evidence))
    finally:
        for _, proc in reversed(children):
            if proc.poll() is None:
                proc.terminate()
            proc.wait()
        for path in (host, client):
            if path.is_file():
                shutil.copyfile(path, evidence / path.name)
    return compare_peer(evidence / host.name, evidence / client.name, mod.name)


def peer_test(mod):
    if mod.generator != 'peer':
        raise ValueError('peer-test 需要 peer 清单。')
    mod.check_sources()
    evidence = mod.work / 'PeerTests' / datetime.now().strftime('%Y%m%d-%H%M%S')
    evidence.mkdir(parents=True)
    print('SDK 双端证据：', evidence, flush=True)
    with tempfile.TemporaryDirectory(prefix='DRG Peer ') as folder:
        sdk = Path(folder)
        copy_sdk(sdk)
        project = sdk / 'FSD.uproject'
        shutil.copyfile(mod.path, sdk / EXAMPLE_MODS / (mod.name + '.json'))
        assets = {}
        for package in mod.owned:
            src = CONTENT / (package + '.uasset')
            dest = sdk / src.relative_to(CONTENT.parent)
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, dest)
            assets[package] = sha256(dest)
        commandlet('DRGPeer', evidence / 'Harness.log', '-Harness', '-nullrhi', '-ModId=' + mod.name,
                   '-Entry=' + mod.data['entry'], marker='DRG_PEER_HARNESS_OK', project=project)
        result = exercise(project, mod, evidence)
        result.update(scope='UE 4.27.2 SDK loopback, not retail', assets=assets)
        (evidence / 'Results.json').write_text(json_text(result), encoding='utf-8')
        print(json_text(result))
