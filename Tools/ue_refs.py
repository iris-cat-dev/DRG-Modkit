"""Runs inside the UE PythonScript commandlet, not desktop Python."""
import json
import os
from pathlib import Path

import unreal

path = Path(os.environ['DRG_REFS_REQUEST'])
packages = json.loads(path.read_text(encoding='utf-8'))
registry = unreal.AssetRegistryHelpers.get_asset_registry()
registry.scan_paths_synchronous(['/Game'], force_rescan=True)
options = unreal.AssetRegistryDependencyOptions(
    include_hard_package_references=True, include_soft_package_references=True,
    include_hard_management_references=False, include_soft_management_references=False,
    include_searchable_names=False)
result = {}
for name in packages:
    assets = registry.get_assets_by_package_name(name, include_only_on_disk_assets=True)
    if not assets:
        raise RuntimeError('Package not in the asset registry: ' + name)
    result[name] = {
        'classes': sorted({str(a.asset_class) for a in assets}),
        'dependencies': sorted(map(str, registry.get_dependencies(name, options) or [])),
        'referencers': sorted(map(str, registry.get_referencers(name, options) or []))
    }
path.with_name('References.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
unreal.log('DRG_REFS_OK')
