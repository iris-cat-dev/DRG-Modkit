#include "Presentation/Presentation.h"
#include "Common/DRGChecks.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/SCS_Node.h"
#include "Engine/SimpleConstructionScript.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "Materials/Material.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Misc/PackageName.h"
#include "UObject/MetaData.h"
#include "UObject/Package.h"
#include "UObject/StructOnScope.h"

namespace DRGPresentation
{
namespace Gallery
{
bool GearIcons(const FRecipe& R, const FString& Full, const FString& Border, const FString& Source, bool Verify);

// Mirror gallery.py even for a direct commandlet invocation. Never interpret a recipe path as a filename.
static bool Package(const FJsonObject& Json, const TCHAR* Field, const TCHAR* Root, const TCHAR* Prefix,
    FString& Path, const TCHAR* Default = nullptr)
{
    FString Relative;
    if (!Json.HasField(Field) && Default) Relative = Default;
    else if (!Json.HasTypedField<EJson::String>(Field) || !Json.TryGetStringField(Field, Relative)) return false;
    if (!Relative.StartsWith(Root, ESearchCase::CaseSensitive) || Relative.Contains(TEXT("//"))) return false;
    for (TCHAR C : Relative)
        if (!(C >= 'a' && C <= 'z') && !(C >= 'A' && C <= 'Z') && !(C >= '0' && C <= '9') &&
            C != '/' && C != '_' && C != '+' && C != '-') return false;
    Path = TEXT("/Game/") + Relative;
    const FString Leaf = FPackageName::GetLongPackageAssetName(Path);
    const bool Nested = Relative.Len() > FCString::Strlen(Root) + Leaf.Len();
    return Nested == (FCString::Strcmp(Field, TEXT("path")) == 0) && Leaf.StartsWith(Prefix, ESearchCase::CaseSensitive) &&
        Leaf.Len() > FCString::Strlen(Prefix) && Path.Len() + Leaf.Len() + 3 < NAME_SIZE &&
        !Path.Contains(TEXT("/LPT0/")) && !Path.Contains(TEXT("/COM0/")) && FPaths::ValidatePath(Path) &&
        FPackageName::IsValidLongPackageName(Path) && FPackageName::IsValidObjectPath(Path + TEXT(".") + Leaf);
}

static UObject* CameraKey(const FString& Path, bool Verify)
{
    static const FName Marker(TEXT("DRGModkitVirtual"));
    UClass* Type = FSD(TEXT("IconGenerationCameraKey"));
    const FString Name = FPackageName::GetLongPackageAssetName(Path);
    if (!FPackageName::DoesPackageExist(Path))
    {
        const FString Base = FPackageName::LongPackageNameToFilename(Path);
        if (Verify || !CanCreatePackage(Path) || FPaths::FileExists(Base + TEXT(".uexp")) ||
            FPaths::FileExists(Base + TEXT(".ubulk")) || FPaths::FileExists(Base + TEXT(".uptnl"))) return nullptr;
        auto* Key = NewObject<UObject>(CreatePackage(*Path), Type, *Name, RF_Public | RF_Standalone);
        auto* Meta = Key->GetOutermost()->GetMetaData();
        Meta->RootMetaDataMap.Add(Marker, TEXT("1"));
        Meta->SetValue(Key, Marker, TEXT("1"));
        return Save(Key) ? Key : nullptr;
    }
    auto* Pkg = LoadPackage(nullptr, *Path, LOAD_NoRedirects);
    auto* Key = Pkg ? FindObjectFast<UObject>(Pkg, *Name) : nullptr;
    auto* Meta = Pkg ? FindObjectFast<UMetaData>(Pkg, FName(NAME_PackageMetaData)) : nullptr;
    const FString* Tag = Meta ? Meta->RootMetaDataMap.Find(Marker) : nullptr;
    if (!Key || Key->GetClass() != Type || !Key->HasAllFlags(RF_Public | RF_Standalone) ||
        !Key->GetPathName().Equals(Path + TEXT(".") + Name, ESearchCase::CaseSensitive) ||
        !Tag || *Tag != TEXT("1") || Meta->GetValue(Key, Marker) != TEXT("1"))
    {
        UE_LOG(LogTemp, Error, TEXT("Not a virtual IconGenerationCameraKey, refusing to replace %s"), *Path);
        return nullptr;
    }
    return Key;
}

static bool Vector(const FJsonObject& Json, const TCHAR* Field, FVector& Result)
{
    if (!Json.HasField(Field)) return true;
    const TArray<TSharedPtr<FJsonValue>>* Values = nullptr;
    if (!Json.TryGetArrayField(Field, Values) || Values->Num() != 3) return false;
    for (int32 I = 0; I < 3; ++I)
    {
        const auto& Value = (*Values)[I];
        if (Value->Type != EJson::Number || !FMath::IsFinite(Value->AsNumber()) || FMath::Abs(Value->AsNumber()) > 1.e6)
            return false;
        Result[I] = static_cast<float>(Value->AsNumber());
    }
    return true;
}

static bool Exercise(const FRecipe& R, UClass* Type, const FTransform& Pose)
{
    return DRGChecks::InWorld([&](UWorld* World)
    {
        auto* Actor = World->SpawnActor<AActor>(Type);
        if (!Actor) return false;
        TInlineComponentArray<UStaticMeshComponent*> Parts(Actor);
        if (Parts.Num() != 1) return false;
        auto* Part = Parts[0];
        UFunction* Skin = Actor->FindFunction(TEXT("OnSkinItem"));
        if (!Skin || !Skin->Script.Num() || Part->GetStaticMesh() != R.Model || !Part->IsVisible() ||
            Part->IsCollisionEnabled() || Part->GetAttachParent() != Actor->GetRootComponent() ||
            !Part->GetRelativeTransform().Equals(Pose)) return false;
        auto MaterialsMatch = [&]()
        {
            for (int32 I = 0; I < Part->GetNumMaterials(); ++I)
                if (Part->GetMaterial(I) != (R.Material ? R.Material : R.Model->GetMaterial(I))) return false;
            return true;
        };
        if (!MaterialsMatch()) return false;
        // The native terminal can repaint the preview. Exercise the saved override, not just its graph.
        auto* Paint = UMaterialInstanceDynamic::Create(UMaterial::GetDefaultMaterial(MD_Surface), Actor);
        if (!Paint) return false;
        for (int32 I = 0; I < Part->GetNumMaterials(); ++I) Part->SetMaterial(I, Paint);
        FStructOnScope Params(Skin);
        Actor->ProcessEvent(Skin, Params.GetStructMemory());
        return MaterialsMatch() && Actor->SetActorRotation(FRotator(0, 90, 0)) &&
            Part->GetComponentTransform().Equals(Pose * Actor->GetActorTransform(), 0.001f);
    });
}

static bool Terminal(const FRecipe& R, const FJsonObject& Json, bool Verify)
{
    FString Path, Normal, Close;
    const TCHAR* Keys = TEXT("Character/Vanity2/IconKeys/");
    if (!R.Model || !R.Model->GetStaticMaterials().Num() ||
        !Package(Json, TEXT("path"), TEXT("WeaponsNTools/"), TEXT("PRW_"), Path) ||
        !Package(Json, TEXT("camera"), Keys, TEXT("IKey_"), Normal, TEXT("Character/Vanity2/IconKeys/IKey_WeaponMedium")) ||
        !Package(Json, TEXT("closeUp"), Keys, TEXT("IKey_"), Close, TEXT("Character/Vanity2/IconKeys/IKey_WeaponMedium_CloseUp")) ||
        (!Verify && !CanCreatePackage(Path))) return false;
    FVector Angles = FVector::ZeroVector, Scale = FVector::OneVector;
    if (!Vector(Json, TEXT("rotation"), Angles) || !Vector(Json, TEXT("scale"), Scale) || Scale.GetMin() <= 0.f) return false;
    const FRotator Rotation(Angles.X, Angles.Y, Angles.Z);
    FVector Location = -Rotation.RotateVector(R.Model->GetBounds().Origin * Scale);
    if (!Vector(Json, TEXT("location"), Location)) return false;
    const FTransform Pose(Rotation, Location, Scale);
    UObject* NormalKey = CameraKey(Normal, Verify);
    if (!NormalKey) return false;
    UObject* CloseKey = Close.Equals(Normal, ESearchCase::CaseSensitive) ? NormalKey : CameraKey(Close, Verify);
    if (!CloseKey) return false;
    UClass* Parent = FSD(TEXT("ItemPreviewActor"));
    auto* NormalProp = FindFProperty<FObjectProperty>(Parent, TEXT("CameraKey_Normal"));
    auto* CloseProp = FindFProperty<FObjectProperty>(Parent, TEXT("CameraKey_CloseUp"));
    if (!NormalProp || !CloseProp || NormalProp->PropertyClass != NormalKey->GetClass() ||
        CloseProp->PropertyClass != CloseKey->GetClass()) return false;
    if (Verify)
    {
        const FString Object = Path + TEXT(".") + FPackageName::GetLongPackageAssetName(Path);
        auto* BP = LoadObject<UBlueprint>(nullptr, *Object, nullptr, LOAD_NoRedirects);
        UClass* Type = BP ? BP->GeneratedClass : nullptr;
        return Type && BP->Status != BS_Error && BP->ParentClass == Parent && Type->GetSuperClass() == Parent &&
            Type->ClassGeneratedBy == BP && Type->GetPathName().Equals(Object + TEXT("_C"), ESearchCase::CaseSensitive) &&
            NormalProp->GetObjectPropertyValue_InContainer(Type->GetDefaultObject()) == NormalKey &&
            CloseProp->GetObjectPropertyValue_InContainer(Type->GetDefaultObject()) == CloseKey && Exercise(R, Type, Pose);
    }
    Flow G(Path, Parent);
    auto* Script = G.BP->SimpleConstructionScript;
    auto* Pivot = Script->CreateNode(USceneComponent::StaticClass(), "DisplayPivot");
    Script->AddNode(Pivot);
    auto* Node = Script->CreateNode(UStaticMeshComponent::StaticClass(), "DisplayModel");
    Pivot->AddChildNode(Node);
    auto* Part = CastChecked<UStaticMeshComponent>(Node->ComponentTemplate);
    Part->SetMobility(EComponentMobility::Movable);
    if (!Part->SetStaticMesh(R.Model)) return false;
    Part->SetRelativeTransform(Pose);
    Part->SetCollisionProfileName(TEXT("NoCollision"));
    Part->SetGenerateOverlapEvents(false);
    Part->SetCanEverAffectNavigation(false);
    Part->bReceivesDecals = false;
    if (R.Material)
        for (int32 I = 0; I < Part->GetNumMaterials(); ++I) Part->SetMaterial(I, R.Material);
    if (!G.Compile()) return false;
    G.Event("OnSkinItem");
    for (int32 I = 0; I < R.Model->GetStaticMaterials().Num(); ++I)
    {
        auto* Mesh = G.Get("DisplayModel");
        if (R.Material) G.Method(Mesh, "SetMaterial", {{"ElementIndex", I}, {"Material", R.Material}});
        else G.Method(Mesh, "SetMaterial", {{"ElementIndex", I}});
    }
    if (!G.Compile()) return false;
    UObject* Defaults = G.BP->GeneratedClass->GetDefaultObject();
    NormalProp->SetObjectPropertyValue_InContainer(Defaults, NormalKey);
    CloseProp->SetObjectPropertyValue_InContainer(Defaults, CloseKey);
    return Save(G.BP);
}

static bool Icons(const FRecipe& R, const FJsonObject& Json, bool Verify)
{
    const TCHAR* Root = TEXT("UI/Art/Icons/Icons_Gear/");
    FString Full, Border, Source;
    if (!Package(Json, TEXT("full"), Root, TEXT("GearIcon_"), Full) ||
        !Package(Json, TEXT("border"), Root, TEXT("GearIcon_"), Border) ||
        !Full.EndsWith(TEXT("_Full"), ESearchCase::CaseSensitive) ||
        FPackageName::GetLongPackageAssetName(Full).Len() <= FCString::Strlen(TEXT("GearIcon__Full")) ||
        !Border.Equals(Full.LeftChop(4) + TEXT("Border"), ESearchCase::CaseSensitive) ||
        (!Verify && (!CanCreatePackage(Full) || !CanCreatePackage(Border)))) return false;
    if (Json.HasField(TEXT("source")))
    {
        if (!Json.HasTypedField<EJson::String>(TEXT("source")) || !Json.TryGetStringField(TEXT("source"), Source) ||
            !FPaths::GetExtension(Source).Equals(TEXT("png"), ESearchCase::IgnoreCase)) return false;
        Source = FPaths::ConvertRelativePathToFull(FPaths::ConvertRelativePathToFull(FPaths::ProjectDir()), MoveTemp(Source));
    }
    return GearIcons(R, Full, Border, Source, Verify);
}
}

bool Preview(FRecipe& R, bool Verify)
{
    if (!R.Data->HasField(TEXT("equipment"))) return true;
    const TSharedPtr<FJsonObject>* Equipment = nullptr;
    if (!R.Data->TryGetObjectField(TEXT("equipment"), Equipment)) return false;
    const TSharedPtr<FJsonObject>* Settings = nullptr;
    if ((*Equipment)->HasField(TEXT("preview")) && (!(*Equipment)->TryGetObjectField(TEXT("preview"), Settings) ||
        !Gallery::Terminal(R, **Settings, Verify)))
    {
        UE_LOG(LogTemp, Error, TEXT("equipment.preview: invalid package, camera keys, model, pivot or skin callback"));
        return false;
    }
    if ((*Equipment)->HasField(TEXT("icons")) && (!(*Equipment)->TryGetObjectField(TEXT("icons"), Settings) ||
        !Gallery::Icons(R, **Settings, Verify)))
    {
        UE_LOG(LogTemp, Error, TEXT("equipment.icons: expected paired gear packages and a non-empty PNG mask or model silhouette"));
        return false;
    }
    return true;
}
}
