#include "DRGMediaCommandlet.h"
#include "Common/DRGGraph.h"
#include "AssetImportTask.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "EdGraph/EdGraph.h"
#include "EdGraph/EdGraphPin.h"
#include "EditorFramework/AssetImportData.h"
#include "Engine/StaticMesh.h"
#include "Factories/FbxFactory.h"
#include "Factories/FbxImportUI.h"
#include "Factories/FbxStaticMeshImportData.h"
#include "Factories/FbxTextureImportData.h"
#include "Factories/SoundCueFactoryNew.h"
#include "Factories/SoundFactory.h"
#include "FindInBlueprintManager.h"
#include "HAL/FileManager.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/Paths.h"
#include "Misc/SecureHash.h"
#include "Serialization/JsonSerializer.h"
#include "Sound/SoundCue.h"
#include "Sound/SoundNodeWavePlayer.h"
#include "Sound/SoundWave.h"
#include "SoundCueGraph/SoundCueGraphNode.h"
#include "SoundCueGraph/SoundCueGraphNode_Root.h"
#include "StaticMeshResources.h"
#include "UObject/Package.h"

DEFINE_LOG_CATEGORY_STATIC(LogDRGMedia, Log, All);

namespace DRGMedia
{
static bool ValidId(const FString& Id)
{
    if (Id.IsEmpty() || Id.Len() > 40) return false;
    for (int32 Index = 0; Index < Id.Len(); ++Index)
    {
        const TCHAR C = Id[Index];
        if ((C >= 'a' && C <= 'z') || (C >= 'A' && C <= 'Z')) continue;
        if (!Index || (C != '_' && !(C >= '0' && C <= '9'))) return false;
    }
    return true;
}

struct WaveInfo
{
    uint16 Channels = 0;
    uint32 Rate = 0;
    uint32 Frames = 0;
};

// Check chunk bounds before handing the file to UE4's importer, which can clamp truncated data.
static bool ReadWaveHeader(const FString& File, WaveInfo& Info)
{
    TUniquePtr<FArchive> In(IFileManager::Get().CreateFileReader(*File));
    if (!In || In->TotalSize() < 44 || In->TotalSize() >= MAX_int32) return false;
    char Tag[4];
    uint32 Size;
    In->Serialize(Tag, 4);
    *In << Size;
    if (In->IsError() || FMemory::Memcmp(Tag, "RIFF", 4) || Size != In->TotalSize() - 8) return false;
    In->Serialize(Tag, 4);
    if (FMemory::Memcmp(Tag, "WAVE", 4)) return false;
    while (!In->IsError() && In->Tell() + 8 <= In->TotalSize())
    {
        In->Serialize(Tag, 4);
        *In << Size;
        const int64 End = In->Tell() + Size + (Size & 1);
        if (In->IsError() || End > In->TotalSize()) return false;
        if (!FMemory::Memcmp(Tag, "fmt ", 4))
        {
            if (Size < 16 || Info.Rate) return false;
            uint16 Format, Align, Bits;
            uint32 BytesPerSecond;
            *In << Format << Info.Channels << Info.Rate << BytesPerSecond << Align << Bits;
            if (In->IsError() || Format != 1 || Bits != 16 || (Info.Channels != 1 && Info.Channels != 2) || !Info.Rate ||
                Align != Info.Channels * 2 || BytesPerSecond != uint64(Info.Rate) * Align) return false;
        }
        else if (!FMemory::Memcmp(Tag, "data", 4))
        {
            if (!Info.Rate || !Size || Size % (Info.Channels * 2)) return false;
            Info.Frames = Size / (Info.Channels * 2);
            return true;
        }
        In->Seek(End);
    }
    return false;
}

struct Recipe
{
    FString Audio, Model;
    WaveInfo Info;
};

static bool ReadRecipe(const FString& Id, Recipe& Out)
{
    const FString Project = FPaths::ConvertRelativePathToFull(FPaths::ProjectDir());
    const FString File = Project / TEXT("Mods") / (Id + TEXT(".json"));
    FString Source, Generator;
    TSharedPtr<FJsonObject> Json;
    if (!FFileHelper::LoadFileToString(Source, *File) ||
        !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Source), Json) || !Json.IsValid() ||
        !Json->TryGetStringField(TEXT("generator"), Generator) || !Generator.Equals(TEXT("media"), ESearchCase::CaseSensitive)) return false;
    auto ReadPath = [&](const TCHAR* Key, FString& Path)
    {
        if (!Json->HasField(Key)) return true;
        if (!Json->HasTypedField<EJson::String>(Key) || !Json->TryGetStringField(Key, Path) || Path.IsEmpty()) return false;
        Path = FPaths::ConvertRelativePathToFull(Project, MoveTemp(Path));
        return IFileManager::Get().FileSize(*Path) > 0;
    };
    if (!ReadPath(TEXT("audio"), Out.Audio) || !ReadPath(TEXT("model"), Out.Model) ||
        (Out.Audio.IsEmpty() && Out.Model.IsEmpty())) return false;
    if (!Out.Audio.IsEmpty() && (!Out.Audio.EndsWith(TEXT(".wav")) || !ReadWaveHeader(Out.Audio, Out.Info)))
    {
        UE_LOG(LogDRGMedia, Error, TEXT("Expected a nonempty mono/stereo 16-bit PCM WAV: %s"), *Out.Audio);
        return false;
    }
    return Out.Model.IsEmpty() || Out.Model.EndsWith(TEXT(".fbx")) || Out.Model.EndsWith(TEXT(".obj"));
}

template<class T>
static T* Import(UFactory* Factory, const FString& Package, const FString& File)
{
    const FString Name = FPackageName::GetLongPackageAssetName(Package);
    bool Canceled = false;
    UPackage* Parent = CreatePackage(*Package);
    const EObjectFlags Flags = RF_Public | RF_Standalone;
    T* Asset;
    if (File.IsEmpty())
    {
        Asset = Cast<T>(Factory->FactoryCreateNew(T::StaticClass(), Parent, *Name, Flags, nullptr, GWarn));
    }
    else
    {
        auto* Task = NewObject<UAssetImportTask>(Factory);
        Task->bAutomated = true;
        Factory->SetAssetImportTask(Task);
        Asset = Cast<T>(Factory->ImportObject(T::StaticClass(), Parent, *Name, Flags, File, TEXT(""), Canceled));
    }
    const bool Extra = Factory->GetAdditionalImportedObjects().Num() != 0;
    Factory->CleanUp();
    if (!Asset || Canceled || Extra || !Asset->GetPathName().Equals(Package + TEXT(".") + Name, ESearchCase::CaseSensitive))
    {
        UE_LOG(LogDRGMedia, Error, TEXT("Expected exactly one %s at %s, got %s"), *T::StaticClass()->GetName(), *Package, *GetPathNameSafe(Asset));
        return nullptr;
    }
    return Asset;
}

static UStaticMesh* ImportMesh(const FString& Package, const FString& File)
{
    auto* Factory = NewObject<UFbxFactory>();
    Factory->SetDetectImportTypeOnImport(false);
    auto* UI = Factory->ImportUI;
    UI->bAutomatedImportShouldDetectType = false;
    UI->MeshTypeToImport = FBXIT_StaticMesh;
    UI->OriginalImportType = FBXIT_StaticMesh;
    UI->bImportMesh = true;
    UI->bOverrideFullName = true;
    UI->bImportAsSkeletal = false;
    UI->bImportAnimations = false;
    UI->bCreatePhysicsAsset = false;
    UI->bImportMaterials = false;
    UI->bImportTextures = false;
    UI->TextureImportData->MaterialSearchLocation = EMaterialSearchLocation::DoNotSearch;
    auto* Data = UI->StaticMeshImportData;
    Data->bCombineMeshes = true;
    Data->bImportMeshLODs = false;
    Data->StaticMeshLODGroup = NAME_None;
    Data->bRemoveDegenerates = true;
    Data->ImportTranslation = FVector::ZeroVector;
    Data->ImportRotation = FRotator::ZeroRotator;
    Data->ImportUniformScale = 1.f;
    Data->bTransformVertexToAbsolute = true;
    Data->bBakePivotInVertex = false;
    Data->bConvertScene = true;
    Data->bConvertSceneUnit = true;
    Data->bForceFrontXAxis = false;
    auto* Mesh = Import<UStaticMesh>(Factory, Package, File);
    // UE4's UFactory deliberately skips the source hash for files of at least 1 GiB.
    if (Mesh && Mesh->AssetImportData && IFileManager::Get().FileSize(*File) >= (int64(1) << 30))
        Mesh->AssetImportData->Update(File);
    return Mesh;
}

static bool CheckMesh(UStaticMesh* Mesh)
{
    const auto* Data = Mesh->GetRenderData();
    if (!Data || !Data->LODResources.Num() || !Mesh->GetNumSourceModels()) return false;
    const auto& LOD = Data->LODResources[0];
    const auto Bounds = Mesh->GetBounds();
    UE_LOG(LogDRGMedia, Display, TEXT("DRG_MEDIA_MODEL %s lods=%d vertices=%d triangles=%d uv=%d slots=%d extent_cm=(%s)"),
        *Mesh->GetPathName(), Data->LODResources.Num(), LOD.GetNumVertices(), LOD.GetNumTriangles(), LOD.GetNumTexCoords(),
        Mesh->GetStaticMaterials().Num(), *Bounds.BoxExtent.ToString());
    return LOD.GetNumVertices() >= 3 && LOD.GetNumTriangles() > 0 && LOD.Sections.Num() &&
        !Bounds.Origin.ContainsNaN() && !Bounds.BoxExtent.ContainsNaN() && FMath::IsFinite(Bounds.SphereRadius) && Bounds.SphereRadius > 0.f;
}

static bool CheckCue(USoundCue* Cue, USoundWave* Wave)
{
    auto* Player = Cast<USoundNodeWavePlayer>(Cue->FirstNode);
    auto* Graph = Cue->GetGraph();
    if (!Graph || !Player || Player->GetSoundWave() != Wave || Player->bLooping ||
        Cue->AllNodes.Num() != 1 || Cue->AllNodes[0] != Player || !FMath::IsNearlyEqual(Cue->GetDuration(), Wave->Duration)) return false;
    // FirstNode drives playback. Also require the corresponding editable graph edge in both directions.
    auto* Node = Cast<USoundCueGraphNode>(Player->GetGraphNode());
    TArray<USoundCueGraphNode_Root*> Roots;
    Graph->GetNodesOfClass(Roots);
    if (!Node || Node->SoundNode != Player || !Graph->Nodes.Contains(Node) || Node->Pins.Num() != 1 ||
        Roots.Num() != 1 || Roots[0]->Pins.Num() != 1) return false;
    const auto* Out = Node->Pins[0];
    const auto* In = Roots[0]->Pins[0];
    return Out && In && Out->Direction == EGPD_Output && In->Direction == EGPD_Input &&
        Out->LinkedTo.Num() == 1 && Out->LinkedTo[0] == In && In->LinkedTo.Num() == 1 && In->LinkedTo[0] == Out;
}

static bool CheckAudio(const WaveInfo& Info, USoundWave* Wave, USoundCue* Cue)
{
    const float Seconds = float(Info.Frames) / Info.Rate;
    const float Rate = Wave->GetSampleRateForCurrentPlatform();
    const bool Linked = CheckCue(Cue, Wave);
    UE_LOG(LogDRGMedia, Display, TEXT("DRG_MEDIA_AUDIO %s channels=%d rate=%.0f frames=%u seconds=%.6f bytes=%lld cue=%s linked=%d"),
        *Wave->GetPathName(), Wave->NumChannels, Rate, Info.Frames, Wave->Duration,
        Wave->RawData.GetBulkDataSize(), *Cue->GetPathName(), int32(Linked));
    return Linked && Wave->NumChannels == Info.Channels && Rate == float(Info.Rate) &&
        Wave->Duration > 0.f && FMath::IsNearlyEqual(Wave->Duration, Seconds, 0.5f / Info.Rate);
}

static bool Generate(const Recipe& Config, const FString& WavePath, const FString& CuePath, const FString& MeshPath)
{
    using namespace DRGModkit;
    if (!Config.Audio.IsEmpty() && (!CanCreatePackage(WavePath) || !CanCreatePackage(CuePath))) return false;
    if (!Config.Model.IsEmpty() && !CanCreatePackage(MeshPath)) return false;
    UStaticMesh* Mesh = nullptr;
    USoundWave* Wave = nullptr;
    USoundCue* Cue = nullptr;
    if (!Config.Model.IsEmpty())
    {
        Mesh = ImportMesh(MeshPath, Config.Model);
        if (!Mesh || !CheckMesh(Mesh)) return false;
    }
    if (!Config.Audio.IsEmpty())
    {
        auto* SoundFactory = NewObject<USoundFactory>();
        SoundFactory->bAutoCreateCue = false;
        Wave = Import<USoundWave>(SoundFactory, WavePath, Config.Audio);
        if (!Wave) return false;
        auto* CueFactory = NewObject<USoundCueFactoryNew>();
        CueFactory->InitialSoundWaves.Add(Wave);
        Cue = Import<USoundCue>(CueFactory, CuePath, FString());
        if (!Cue || !CheckAudio(Config.Info, Wave, Cue)) return false;
    }
    return (!Wave || (Save(Wave) && Save(Cue))) && (!Mesh || Save(Mesh));
}

template<class T>
static T* Reload(const FString& Package, FName ExpectedDependency = NAME_None)
{
    const FString Path = Package + TEXT(".") + FPackageName::GetLongPackageAssetName(Package);
    auto* Asset = LoadObject<T>(nullptr, *Path, nullptr, LOAD_NoRedirects);
    if (!Asset || !Asset->GetPathName().Equals(Path, ESearchCase::CaseSensitive)) return nullptr;
    auto& Registry = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry")).Get();
    Registry.ScanFilesSynchronous({FPackageName::LongPackageNameToFilename(Package, FPackageName::GetAssetPackageExtension())}, true);
    TArray<FName> Names;
    if (!Registry.GetDependencies(FName(*Package), Names))
    {
        UE_LOG(LogDRGMedia, Error, TEXT("Cannot read dependencies of %s"), *Package);
        return nullptr;
    }
    bool Valid = ExpectedDependency.IsNone() || Names.Contains(ExpectedDependency);
    for (const FName Name : Names)
    {
        const FString Ref = Name.ToString();
        UE_LOG(LogDRGMedia, Display, TEXT("DRG_MEDIA_DEP %s -> %s"), *Package, *Ref);
        if (Ref.StartsWith(TEXT("/Game/")) && Name != ExpectedDependency) Valid = false;
    }
    if (!Valid) UE_LOG(LogDRGMedia, Error, TEXT("Unexpected or missing /Game dependency for %s"), *Package);
    return Valid ? Asset : nullptr;
}

static bool Verify(const Recipe& Config, const FString& WavePath, const FString& CuePath, const FString& MeshPath)
{
    if (!Config.Audio.IsEmpty())
    {
        auto* Wave = Reload<USoundWave>(WavePath);
        auto* Cue = Reload<USoundCue>(CuePath, FName(*WavePath));
        if (!Wave || !Cue || !CheckAudio(Config.Info, Wave, Cue)) return false;
        // UE4 keeps the entire source WAV in editor bulk data for mono/stereo PCM.
        TArray<uint8> Source;
        if (!FFileHelper::LoadFileToArray(Source, *Config.Audio) || Wave->RawData.GetBulkDataSize() != Source.Num())
        {
            UE_LOG(LogDRGMedia, Error, TEXT("Cannot match wave bulk size to %s"), *Config.Audio);
            return false;
        }
        const void* Raw = Wave->RawData.LockReadOnly();
        const bool Matches = Raw && !FMemory::Memcmp(Raw, Source.GetData(), Source.Num());
        Wave->RawData.Unlock();
        if (!Matches)
        {
            UE_LOG(LogDRGMedia, Error, TEXT("Wave bulk data differs from %s"), *Config.Audio);
            return false;
        }
    }
    if (!Config.Model.IsEmpty())
    {
        auto* Mesh = Reload<UStaticMesh>(MeshPath);
        if (!Mesh || !CheckMesh(Mesh) || !Mesh->AssetImportData) return false;
        const auto& Sources = Mesh->AssetImportData->GetSourceData().SourceFiles;
        if (Sources.Num() != 1 || !Sources[0].FileHash.IsValid() || Sources[0].FileHash != FMD5Hash::HashFile(*Config.Model))
        {
            UE_LOG(LogDRGMedia, Error, TEXT("Mesh import fingerprint does not match %s"), *Config.Model);
            return false;
        }
    }
    return true;
}
}

int32 UDRGMediaCommandlet::Main(const FString& Params)
{
    using namespace DRGMedia;
    FString Id;
    Recipe Config;
    if (!FParse::Value(*Params, TEXT("ModId="), Id) || !ValidId(Id) || !ReadRecipe(Id, Config))
    {
        UE_LOG(LogDRGMedia, Error, TEXT("Expected -ModId=<id> and Mods/%s.json with generator=media and audio (.wav) and/or model (.fbx/.obj) source files"), *Id);
        return 1;
    }
    FFindInBlueprintSearchManager::Get();
    const FString Root = TEXT("/Game/") + Id + TEXT("/");
    const FString Wave = Root + TEXT("SW_Audio");
    const FString Cue = Root + TEXT("SC_Audio");
    const FString Mesh = Root + TEXT("SM_Model");
    const bool bVerify = FParse::Param(*Params, TEXT("Verify"));
    if (!(bVerify ? Verify(Config, Wave, Cue, Mesh) : Generate(Config, Wave, Cue, Mesh)))
    {
        UE_LOG(LogDRGMedia, Error, TEXT("Media %s failed for %s"), bVerify ? TEXT("verification") : TEXT("generation"), *Id);
        return 1;
    }
    UE_LOG(LogDRGMedia, Display, TEXT("%s %s"), bVerify ? TEXT("DRG_MEDIA_OK") : TEXT("DRG_MEDIA_GENERATED"), *Id);
    return 0;
}
