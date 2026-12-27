"""Run via PythonScript in the disposable regression project, after importing QAMedia."""
import unreal as ue


tools = ue.AssetToolsHelpers.get_asset_tools()
folder = '/Game/QAData'
table_factory = ue.DataTableFactory()
table_factory.set_editor_property('struct', ue.load_object(None, '/Script/FSD.PricingTierEntry'))
table = tools.create_asset('DT_Prices', folder, ue.DataTable, table_factory)
values = ('Name,CreditCost,Material1,Material2,Material3\n'
          'Alpha,"(Min=30,Max=60)",(),(),()\n'
          'Beta,"(Min=40,Max=80)",(),(),()')
if not table or not ue.DataTableFunctionLibrary.fill_data_table_from_csv_string(table, values):
    raise RuntimeError('Cannot import the price table')

cue = tools.duplicate_asset('Original', folder, ue.load_asset('/Game/QAMedia/SC_Audio'))
factory = ue.DataAssetFactory()
factory.set_editor_property('data_asset_class', ue.EnemyDetonationSetting)
asset = tools.create_asset('Resistance', folder, ue.EnemyDetonationSetting, factory)
asset.set_editor_property('fire_sound', cue)
asset.set_editor_property('ice_sound', cue)
for obj in (table, cue, asset):
    if not obj or not ue.EditorAssetLibrary.save_loaded_asset(obj):
        raise RuntimeError('Cannot save the QA assets')
