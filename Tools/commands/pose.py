"""Presentation animation settings and cooked skeleton dependency."""
from pathlib import Path


DEFAULT_RIG = '/Game/CharacterStructure/Rig/3P_Dwarf_Rig_Skeleton'


def layout(data):
    if 'animation' not in data:
        return [], [], {}
    config = data['animation']
    fields = {'source', 'rig', 'slot', 'rate', 'blendIn', 'blendOut'}
    if not isinstance(config, dict) or config.keys() - fields:
        raise ValueError('animation 只支持 source、rig、slot、rate、blendIn、blendOut。')
    source = config.get('source')
    if not isinstance(source, str) or '\0' in source or Path(source).suffix.lower() != '.json':
        raise ValueError('animation.source 需要本地骨轨 JSON 文件。')

    rig = config.get('rig', DEFAULT_RIG)
    if not isinstance(rig, str) or not rig.startswith('/Game/') or '/' not in rig[6:]:
        raise ValueError('animation.rig 需要完整的 /Game/目录/骨架 包名。')
    from core.mod import packages
    declarations = packages([rig[6:]])
    leaf = rig.rsplit('/', 1)[1]
    if leaf.lower() in ('none', 'packagemetadata') or len(rig) + len(leaf) + 1 >= 1024:
        raise ValueError('animation.rig 对象名保留或路径过长。')
    slot = config.get('slot', 'DefaultSlot')
    if (not isinstance(slot, str) or not slot or slot.strip() != slot or slot.lower() == 'none'
            or '\0' in slot or len(slot.encode('utf-16-le')) >= 2048):
        raise ValueError('animation.slot 必须是有效的动画槽名。')
    for key in ('rate', 'blendIn', 'blendOut'):
        if key not in config:
            continue
        value = config[key]
        if type(value) not in (int, float) or not 0 <= value <= 3.4028234663852886e38:
            raise ValueError('animation.{} 必须是有限非负浮点数。'.format(key))
        if key == 'rate' and value < 1.1754943508222875e-38:
            raise ValueError('animation.rate 必须是正的单精度播放倍率。')
    return ['A_Motion'], declarations, {'A_Motion': [rig[6:]]}
