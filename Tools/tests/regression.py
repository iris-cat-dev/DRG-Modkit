"""Run the real CLI, commandlets and packager in a fresh, disposable SDK."""
from datetime import datetime
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from core.engine import WORK
from core.mod import json_text
from tests import copy_sdk, require
from tests import acceptance, event_index, history, hud, lab, lifecycle, locale_flow, projects, release, report, settings, trace
from tests import art, cosmetic, expressions, legacy, presentation, retarget, scene
from tests.assets import inspect_assets
from tests.entry import build_entry, switch_entry
from tests.hub import hub_regression
from tests.pipeline import capture_regression, data_regression, media_regression
from tests.probes import patch_regression, probe_regression
from tests.virtual import virtual_regression


def regression():
    evidence = WORK / 'Tests' / datetime.now().strftime('%Y%m%d-%H%M%S')
    evidence.mkdir(parents=True)
    results = {'passed': False, 'scope': 'UE 4.27.2 SDK + Cook + PAK, not retail', 'steps': []}
    print('测试证据：', evidence, flush=True)
    with tempfile.TemporaryDirectory(prefix='DRG QA ') as folder:
        sdk = Path(folder) / 'DRG-Modkit'
        copy_sdk(sdk, full=True)
        work = sdk / 'Saved/Modkit'

        def run(*args, reject=False):
            print('拒绝校验：' if reject else '运行：', *args, flush=True)
            result = subprocess.run([sys.executable, '-B', '-X', 'utf8', 'Tools/modkit.py', *args],
                                    cwd=str(sdk), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    encoding='utf-8', errors='replace')
            results['steps'].append({'command': list(args), 'expect_rejection': reject,
                                     'exit': result.returncode, 'output': result.stdout})
            require(result.returncode == (1 if reject else 0) and 'Traceback' not in result.stdout,
                    '{}\n{}'.format(args, result.stdout))

        try:
            run('doctor')
            run('run', 'SDKBlueprintSmoke', '-nullrhi')
            event_index.regression(sdk, run)
            media_regression(sdk, run)
            retarget.regression(sdk, run)
            presentation.regression(sdk, run)
            expressions.regression(sdk, run)
            art.regression(sdk, run)
            projects.regression(sdk, run)
            data_regression(sdk, run)
            release.regression(sdk, run)
            capture_regression(sdk, run)
            acceptance.regression(sdk, run)
            pak, original = build_entry(sdk, run)
            cosmetic.regression(sdk, run)
            legacy.regression(sdk, run)
            lab.regression(sdk, run)
            scene.regression(sdk, run)
            inspect_assets(sdk, run, pak)
            patch_regression(sdk, run, pak, original)
            history.regression(sdk, run)
            switch_entry(sdk, run, pak, original)
            virtual_regression(sdk, run, pak, original)
            hub_regression(sdk, run)
            probe_regression(sdk, run)
            lifecycle.regression(sdk, run)
            hud.regression(sdk, run)
            report.regression(sdk, run)
            settings.regression(sdk, run)
            locale_flow.regression(sdk, run)
            trace.regression(sdk, run)
            results['passed'] = True
        except Exception as error:
            results['error'] = str(error)
            raise
        finally:
            (evidence / 'Results.json').write_text(json_text(results), encoding='utf-8')
            for path in (*work.rglob('*.log'), *work.glob('*/PeerTests/*/Results.json'),
                         *work.glob('*/Acceptance/*/Report.json'), *work.glob('Lab/*/*/Report.json')):
                dest = evidence / path.relative_to(work)
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(path, dest)
    print('通过：{} 步。未启动零售游戏。'.format(len(results['steps'])))
