#include "DRGVirtualCommandlet.h"
#include "Common/DRGGraph.h"
#include "Components/ActorComponent.h"
#include "Engine/Brush.h"
#include "Engine/DataAsset.h"
#include "Engine/LevelScriptActor.h"
#include "Engine/StaticMesh.h"
#include "Engine/Texture2D.h"
#include "FindInBlueprintManager.h"
#include "GameFramework/WorldSettings.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/Paths.h"
#include "Modules/ModuleManager.h"
#include "RawMesh.h"
#include "Serialization/JsonSerializer.h"
#include "UObject/MetaData.h"
#include "UObject/Package.h"

DEFINE_LOG_CATEGORY_STATIC(LogDRGVirtual, Log, All);

namespace DRGVirtual
{
static const FName Marker(TEXT("DRGModkitVirtual"));

struct FDeclaration
{
    FString Path;
    FName Name;
    UClass* Type = nullptr;
    bool bBlueprint = false;
    bool bExists = false;
};

static bool ValidPath(FDeclaration& Entry)
{
    const FString& Path = Entry.Path;
    if (!Path.StartsWith(TEXT("/Game/"), ESearchCase::CaseSensitive) || Path.Len() >= NAME_SIZE ||
        Path.Contains(TEXT("//")) || !FPackageName::IsValidLongPackageName(Path) || !FPaths::ValidatePath(Path))
        return false;

    for (TCHAR C : Path)
        if (!FChar::IsAlnum(C) && C != '_' && C != '-' && C != '+' && C != '/') return false;
    if (Path.Contains(TEXT("/COM0/")) || Path.Contains(TEXT("/LPT0/")) ||
        Path.EndsWith(TEXT("/COM0")) || Path.EndsWith(TEXT("/LPT0"))) return false;
    const FString Leaf = FPackageName::GetLongPackageAssetName(Path);
    if (Path.Len() + Leaf.Len() + 3 >= NAME_SIZE || !FPackageName::IsValidObjectPath(Path + TEXT(".") + Leaf))
        return false;
    Entry.Name = FName(*Leaf);
    return !Entry.Name.IsNone() && Entry.Name != FName(NAME_PackageMetaData);
}

static UClass* ResolveType(const FString& Path, bool bBlueprint)
{
    // Only consult the Engine and SDK modules. Never load arbitrary user-specified packages.
    const bool bFSD = Path.StartsWith(TEXT("/Script/FSD."), ESearchCase::CaseSensitive);
    if (!bFSD && !Path.StartsWith(TEXT("/Script/Engine."), ESearchCase::CaseSensitive)) return nullptr;
    if (Path.Len() >= NAME_SIZE) return nullptr;
    if (bFSD && !FModuleManager::Get().LoadModule(FName(TEXT("FSD")))) return nullptr;
    const FString Name = FPackageName::ObjectPathToObjectName(Path);
    for (TCHAR C : Name)
        if (!FChar::IsAlnum(C) && C != '_') return nullptr;
    UPackage* Module = FindPackage(nullptr, bFSD ? TEXT("/Script/FSD") : TEXT("/Script/Engine"));
    UClass* Type = Module ? FindObjectFast<UClass>(Module, FName(*Name)) : nullptr;
    if (!Type || !Type->GetPathName().Equals(Path, ESearchCase::CaseSensitive) ||
        !Type->HasAnyClassFlags(CLASS_Native) || Type->ClassWithin != UObject::StaticClass() ||
        Type->HasAnyClassFlags(CLASS_Deprecated | CLASS_NewerVersionExists | CLASS_Transient | CLASS_Interface))
        return nullptr;

    if (bBlueprint)
    {
        if (!FKismetEditorUtilities::CanCreateBlueprintOfClass(Type)) return nullptr;
        if (bFSD)
        {
            const bool bActor = Type->IsChildOf(AActor::StaticClass()) && !Type->IsChildOf(ABrush::StaticClass()) &&
                !Type->IsChildOf(ALevelScriptActor::StaticClass()) && !Type->IsChildOf(AWorldSettings::StaticClass());
            return bActor || Type->IsChildOf(UActorComponent::StaticClass()) || Type->IsChildOf(UDataAsset::StaticClass())
                ? Type : nullptr;
        }
        return Name == TEXT("Actor") || Name == TEXT("Pawn") || Name == TEXT("Character") ||
            Name == TEXT("ActorComponent") || Name == TEXT("SceneComponent") || Name == TEXT("PrimaryDataAsset")
            ? Type : nullptr;
    }

    if (Type->HasAnyClassFlags(CLASS_Abstract)) return nullptr;
    if (bFSD) return Type->IsChildOf(UDataAsset::StaticClass()) ? Type : nullptr;
    static const TCHAR* const Assets[] = {
        TEXT("SoundCue"), TEXT("SoundClass"), TEXT("SoundSubmix"), TEXT("SoundAttenuation"), TEXT("SoundConcurrency"),
        TEXT("StaticMesh"), TEXT("Texture2D"), TEXT("Material"), TEXT("MaterialInstanceConstant"), TEXT("ParticleSystem"),
        TEXT("CurveFloat"), TEXT("CurveVector"), TEXT("CurveLinearColor")
    };
    for (const TCHAR* Allowed : Assets)
        if (Name == Allowed) return Type;
    return nullptr;
}

static bool ReadSpec(const FString& File, TArray<FDeclaration>& Entries)
{
    FString Source;
    if (!FFileHelper::LoadFileToString(Source, *File))
    {
        UE_LOG(LogDRGVirtual, Error, TEXT("Cannot read %s"), *File);
        return false;
    }
    auto Reader = TJsonReaderFactory<>::Create(Source);
    TSharedPtr<FJsonObject> Root;
    const TArray<TSharedPtr<FJsonValue>>* Assets = nullptr;
    if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid() || Root->Values.Num() != 1 ||
        !Root->TryGetArrayField(TEXT("assets"), Assets) || Assets->Num() == 0)
    {
        UE_LOG(LogDRGVirtual, Error, TEXT("%s: expected a non-empty 'assets' array: %s"), *File, *Reader->GetErrorMessage());
        return false;
    }

    Entries.Reserve(Assets->Num());
    TSet<FName> Seen;
    for (int32 Index = 0; Index < Assets->Num(); ++Index)
    {
        const TSharedPtr<FJsonObject>* Row = nullptr;
        if (!(*Assets)[Index]->TryGetObject(Row) || !Row->IsValid() || (*Row)->Values.Num() != 2 ||
            !(*Row)->HasTypedField<EJson::String>(TEXT("path")) ||
            (*Row)->HasTypedField<EJson::String>(TEXT("class")) == (*Row)->HasTypedField<EJson::String>(TEXT("parent")))
        {
            UE_LOG(LogDRGVirtual, Error, TEXT("assets[%d]: expected 'path' and exactly one of 'class' or 'parent' (strings)"), Index);
            return false;
        }
        FDeclaration& Entry = Entries.AddDefaulted_GetRef();
        Entry.Path = (*Row)->GetStringField(TEXT("path"));
        Entry.bBlueprint = (*Row)->HasField(TEXT("parent"));
        if (!ValidPath(Entry))
        {
            UE_LOG(LogDRGVirtual, Error, TEXT("assets[%d]: invalid /Game/ package name '%s'"), Index, *Entry.Path);
            return false;
        }
        bool bDuplicate = false;
        Seen.Add(FName(*Entry.Path), &bDuplicate);
        if (bDuplicate)
        {
            UE_LOG(LogDRGVirtual, Error, TEXT("assets[%d]: duplicate package %s"), Index, *Entry.Path);
            return false;
        }
        const TCHAR* Field = Entry.bBlueprint ? TEXT("parent") : TEXT("class");
        const FString TypePath = (*Row)->GetStringField(Field);
        Entry.Type = ResolveType(TypePath, Entry.bBlueprint);
        if (!Entry.Type)
        {
            UE_LOG(LogDRGVirtual, Error, TEXT("%s: unsupported or unknown %s '%s'"), *Entry.Path, Field, *TypePath);
            return false;
        }
    }
    return true;
}

static bool Matches(const FDeclaration& Entry, UObject* Asset)
{
    if (!Asset || !Asset->HasAllFlags(RF_Public | RF_Standalone)) return false;
    const FString ObjectPath = Entry.Path + TEXT(".") + Entry.Name.ToString();
    if (!Asset->GetPathName().Equals(ObjectPath, ESearchCase::CaseSensitive)) return false;
    if (!Entry.bBlueprint) return Asset->GetClass() == Entry.Type;
    UBlueprint* BP = Cast<UBlueprint>(Asset);
    return BP && BP->GetClass() == UBlueprint::StaticClass() && BP->Status != BS_Error &&
        BP->ParentClass == Entry.Type && BP->GeneratedClass && BP->GeneratedClass->ClassGeneratedBy == BP &&
        BP->GeneratedClass->GetSuperClass() == Entry.Type &&
        BP->GeneratedClass->GetPathName().Equals(ObjectPath + TEXT("_C"), ESearchCase::CaseSensitive);
}

static bool Preflight(FDeclaration& Entry, bool bVerify)
{
    const FString Base = FPackageName::LongPackageNameToFilename(Entry.Path);
    const FString File = Base + FPackageName::GetAssetPackageExtension();
    if (FPaths::FileExists(Base + FPackageName::GetMapPackageExtension()) || FPaths::DirectoryExists(File))
    {
        UE_LOG(LogDRGVirtual, Error, TEXT("%s: conflicting map or directory"), *Entry.Path);
        return false;
    }
    Entry.bExists = FPaths::FileExists(File);
    if (!Entry.bExists)
    {
        if (bVerify || FPaths::FileExists(Base + TEXT(".uexp")) || FPaths::FileExists(Base + TEXT(".ubulk")) ||
            FPaths::FileExists(Base + TEXT(".uptnl")))
        {
            UE_LOG(LogDRGVirtual, Error, TEXT("Missing source package or orphaned sidecar: %s"), *File);
            return false;
        }
        return DRGModkit::CanCreatePackage(Entry.Path);
    }

    UPackage* Package = LoadPackage(nullptr, *Entry.Path, LOAD_NoRedirects);
    UObject* Asset = Package ? FindObjectFast<UObject>(Package, Entry.Name) : nullptr;
    // GetMetaData creates a metadata object when missing. Verification must not do that.
    UMetaData* Meta = Package ? FindObjectFast<UMetaData>(Package, FName(NAME_PackageMetaData)) : nullptr;
    const FString* Tag = Meta ? Meta->RootMetaDataMap.Find(Marker) : nullptr;
    if (!Tag || *Tag != TEXT("1") || !Asset || Meta->GetValue(Asset, Marker) != TEXT("1") || !Matches(Entry, Asset))
    {
        UE_LOG(LogDRGVirtual, Error, TEXT("%s: not a matching DRGModkitVirtual declaration (expected %s %s); refusing to replace"),
            *Entry.Path, Entry.bBlueprint ? TEXT("parent") : TEXT("class"), *Entry.Type->GetPathName());
        return false;
    }
    return true;
}

static void InitMesh(UStaticMesh* Mesh)
{
    // UE4.27 asserts on reload when MeshDescription(0) is absent. Supply only one synthetic triangle.
    FRawMesh Raw;
    Raw.VertexPositions = {FVector::ZeroVector, FVector(1, 0, 0), FVector(0, 1, 0)};
    Raw.WedgeIndices = {0, 1, 2};
    Raw.WedgeTexCoords[0] = {FVector2D::ZeroVector, FVector2D(1, 0), FVector2D(0, 1)};
    Raw.FaceMaterialIndices.Add(0);
    Raw.FaceSmoothingMasks.Add(1);
    Mesh->SetLightingGuid();
    const FName Slot(TEXT("Default"));
    Mesh->GetStaticMaterials().Emplace(nullptr, Slot, Slot);
    FStaticMeshSourceModel& LOD = Mesh->AddSourceModel();
    LOD.BuildSettings.bRecomputeNormals = true;
    LOD.BuildSettings.bRecomputeTangents = true;
    LOD.BuildSettings.bGenerateLightmapUVs = false;
    LOD.SaveRawMesh(Raw);
    Mesh->Build(true);
}

static bool Create(const FDeclaration& Entry)
{
    if (!DRGModkit::CanCreatePackage(Entry.Path)) return false;
    UPackage* Package = CreatePackage(*Entry.Path);
    UObject* Asset = nullptr;
    if (Entry.bBlueprint)
    {
        UBlueprint* BP = FKismetEditorUtilities::CreateBlueprint(Entry.Type, Package, Entry.Name,
            BPTYPE_Normal, UBlueprint::StaticClass(), UBlueprintGeneratedClass::StaticClass());
        if (!BP || !DRGModkit::CompileBlueprint(BP)) return false;
        Asset = BP;
    }
    else
    {
        Asset = NewObject<UObject>(Package, Entry.Type, Entry.Name, RF_Public | RF_Standalone);
        if (auto* Mesh = Cast<UStaticMesh>(Asset)) InitMesh(Mesh);
        if (auto* Texture = Cast<UTexture2D>(Asset))
        {
            const uint8 Pixel[4] = {};
            Texture->Source.Init(1, 1, 1, 1, TSF_BGRA8, Pixel);
        }
    }
    if (!Matches(Entry, Asset))
    {
        UE_LOG(LogDRGVirtual, Error, TEXT("Unexpected type or object path after creating %s"), *Entry.Path);
        return false;
    }
    UMetaData* Meta = Package->GetMetaData();
    Meta->RootMetaDataMap.Add(Marker, TEXT("1"));
    Meta->SetValue(Asset, Marker, TEXT("1"));
    return DRGModkit::Save(Asset);
}
}

int32 UDRGVirtualCommandlet::Main(const FString& Params)
{
    using namespace DRGVirtual;
    FString Spec;
    if (!FParse::Value(*Params, TEXT("Spec="), Spec, false) || Spec.IsEmpty() || FPaths::IsRelative(Spec))
    {
        UE_LOG(LogDRGVirtual, Error, TEXT("Expected -Spec=<absolute JSON path> [-Verify]"));
        return 1;
    }
    const bool bVerify = FParse::Param(*Params, TEXT("Verify"));
    TArray<FDeclaration> Entries;
    if (!ReadSpec(Spec, Entries)) return 1;
    FFindInBlueprintSearchManager::Get();
    for (FDeclaration& Entry : Entries)
        if (!Preflight(Entry, bVerify)) return 1;
    if (bVerify)
    {
        UE_LOG(LogDRGVirtual, Display, TEXT("DRG_VIRTUAL_VERIFY_OK %d"), Entries.Num());
        return 0;
    }
    for (const FDeclaration& Entry : Entries)
        if (!Entry.bExists && !Create(Entry)) return 1;
    UE_LOG(LogDRGVirtual, Display, TEXT("DRG_VIRTUAL_OK %d"), Entries.Num());
    return 0;
}
