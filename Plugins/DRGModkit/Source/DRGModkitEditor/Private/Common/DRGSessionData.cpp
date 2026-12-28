#include "Common/DRGSessionData.h"
#include "Engine/DataAsset.h"
#include "Misc/PackageName.h"

namespace DRGSessionData
{
UObject* Create(const FString& ClassPath, const FString& AssetPath, TFunctionRef<void(Flow&)> DefineValues)
{
    if (!CanCreatePackage(ClassPath) || !CanCreatePackage(AssetPath)) return nullptr;
    Flow Data(ClassPath, UPrimaryDataAsset::StaticClass());
    DefineValues(Data);
    for (const auto& Variable : Data.BP->NewVariables)
    {
        const auto& Type = Variable.VarType;
        const FName Kind = Type.PinCategory;
        if (Type.ContainerType == EPinContainerType::Map ||
            !(Kind == K2::PC_Int || Kind == K2::PC_Float || Kind == K2::PC_String || Kind == K2::PC_Name ||
              Kind == K2::PC_Boolean || Kind == K2::PC_Int64 || Kind == K2::PC_Byte))
        {
            UE_LOG(LogTemp, Error, TEXT("Session field %s must be a scalar or list of plain values"), *Variable.VarName.ToString());
            return nullptr;
        }
    }
    // Only the asset uses these two maps. Snapshot objects have no links to an old map or player.
    Data.MapField("SessionSnapshots", K2::PC_String, K2::PC_Object, nullptr, UPrimaryDataAsset::StaticClass());
    Data.MapField("SessionPinned", K2::PC_String, K2::PC_Boolean);
    for (auto& Variable : Data.BP->NewVariables) Variable.PropertyFlags |= CPF_Transient;
    if (!Data.Finish()) return nullptr;
    auto* Registry = NewObject<UObject>(CreatePackage(*AssetPath), Data.BP->GeneratedClass,
        *FPackageName::GetLongPackageAssetName(AssetPath), RF_Public | RF_Standalone);
    return Save(Registry) ? Registry : nullptr;
}

void Declare(Flow& G, UClass* DataClass, FName Field)
{
    G.Obj("SessionRegistry", DataClass);
    G.Field("SessionKey", K2::PC_String);
    G.Obj(Field, DataClass);
}

bool BindDefaults(Flow& G, UObject* Registry)
{
    if (!G.Compile()) return false;
    UClass* Class = G.BP->GeneratedClass;
    FindFieldChecked<FObjectPropertyBase>(Class, "SessionRegistry")->SetObjectPropertyValue_InContainer(Class->GetDefaultObject(), Registry);
    return Save(G.BP);
}

static Pin Sessions(Flow& G)
{
    return G.Read(G.Get("SessionRegistry"), "SessionSnapshots");
}

static void Identify(Flow& G)
{
    Pin Instance = G.Call(Game::StaticClass(), "GetGameInstance");
    G.Branch(G.Valid(Instance));
    G.Branch(G.Valid(G.Get("SessionRegistry")));
    G.Set("SessionKey", G.Sys("GetPathName", {{"Object", Instance}}));
}

void Begin(Flow& G, UClass* DataClass, FName Field)
{
    Identify(G);
    Pin Registry = G.Get("SessionRegistry");
    // The outer is the asset itself, not the entry actor which goes away during travel.
    Pin Snapshot = G.Call(Game::StaticClass(), "SpawnObject", {{"ObjectClass", DataClass}, {"Outer", Registry}});
    G.Set(Field, G.CastTo(DataClass, Snapshot));
    G.MapAdd(Sessions(G), G.Get("SessionKey"), G.Get(Field));
    G.Branch(G.Valid(G.Get(Field)));
    Pin Pinned = G.Read(Registry, "SessionPinned");
    Pin Already = G.Branch(G.Not(G.MapFind(Pinned, G.Get("SessionKey"))));
    Pin Manager = G.Call(FSD(TEXT("GameFunctionLibrary")), "GetAsyncManager");
    Pin Absent = G.Branch(G.Valid(Manager));
    auto* Fn = FSD(TEXT("AsyncManager"))->FindFunctionByName("AsyncLoadSoftObject");
    auto* Done = G.Callback(TEXT("SessionRetained"), FindFieldChecked<FDelegateProperty>(Fn, "OnLoadComplete")->SignatureFunction);
    G.Method(Manager, "AsyncLoadSoftObject", {{"Item", G.Sys("Conv_ObjectToSoftObjectReference", {{"Object", Registry}})},
        {"persistence", "Permanent"}, {"OnLoadComplete", Port(Done, UK2Node_Event::DelegateOutputName, EGPD_Output)}, {"Priority", "Normal"}});
    Pin Continue = G.Out;
    G.Resume(Port(Done, K2::PN_Then, EGPD_Output));
    G.MapAdd(Pinned, G.Get("SessionKey"), "true");
    G.Resume(Continue);
    G.Branch(G.Valid(G.Get(Field)));
    Wire(Already, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    Wire(Absent, Port(G.Out->GetOwningNode(), K2::PN_Execute));
}

void Take(Flow& G, UClass* DataClass, FName Field)
{
    Identify(G);
    G.Set(Field, G.CastTo(DataClass, G.MapFind(Sessions(G), G.Get("SessionKey"))));
    G.Branch(G.Valid(G.Get(Field)));
    G.MapRemove(Sessions(G), G.Get("SessionKey"));
}

void Discard(Flow& G, FName Field)
{
    // An old world's EndPlay must not erase the new entrance's snapshot.
    G.Branch(G.Valid(G.Get(Field)));
    G.Branch(G.Op("EqualEqual_ObjectObject", G.Get(Field), G.MapFind(Sessions(G), G.Get("SessionKey"))));
    G.MapRemove(Sessions(G), G.Get("SessionKey"));
}
}
