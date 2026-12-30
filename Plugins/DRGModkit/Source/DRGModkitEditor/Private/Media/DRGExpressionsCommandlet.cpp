#include "DRGExpressionsCommandlet.h"
#include "Common/DRGChecks.h"
#include "Common/DRGGraph.h"
#include "Animation/AnimSequence.h"
#include "Animation/AnimNotifies/AnimNotify.h"
#include "Animation/AnimNotifies/AnimNotifyState.h"
#include "Animation/MorphTarget.h"
#include "Animation/Skeleton.h"
#include "Components/SkeletalMeshComponent.h"
#include "Engine/SkeletalMesh.h"
#include "Engine/World.h"
#include "Materials/Material.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Rendering/SkeletalMeshModel.h"
#include "Serialization/JsonSerializer.h"
#include "UObject/Package.h"
#include "UObject/UnrealType.h"

DEFINE_LOG_CATEGORY_STATIC(LogDRGExpressions, Log, All);

namespace DRGExpressions
{
struct Pulse
{
    FName Name;
    float Start, Rise, Fall, End;
};

struct Recipe
{
    FString Source, Target, Skeleton, Mesh;
    TArray<Pulse> Pulses;
    TMap<FName, FSmartName> Curves;
    double MinNeutral = 0;
    double Duration = 0;
};

static bool Read(const FString& File, Recipe& R)
{
    FString Text;
    TSharedPtr<FJsonObject> Json;
    const TArray<TSharedPtr<FJsonValue>>* Items = nullptr;
    if (!FFileHelper::LoadFileToString(Text, *File) || !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Json) ||
        !Json->TryGetStringField(TEXT("source"), R.Source) || !Json->TryGetStringField(TEXT("target"), R.Target) ||
        !Json->TryGetStringField(TEXT("skeleton"), R.Skeleton) || !Json->TryGetStringField(TEXT("mesh"), R.Mesh) ||
        !Json->TryGetNumberField(TEXT("minNeutral"), R.MinNeutral) || !(R.MinNeutral >= 0 && R.MinNeutral <= 1) ||
        (Json->HasField(TEXT("duration")) && (!Json->TryGetNumberField(TEXT("duration"), R.Duration) || !(R.Duration > 0))) ||
        !Json->TryGetArrayField(TEXT("expressions"), Items) || !Items || !Items->Num()) return false;
    R.Pulses.Reserve(Items->Num());
    for (const FString* Path : {&R.Source, &R.Target, &R.Skeleton, &R.Mesh})
        if (!Path->StartsWith(TEXT("/Game/")) || !FPackageName::IsValidLongPackageName(*Path)) return false;
    if (R.Target.Equals(R.Source, ESearchCase::IgnoreCase)) return false;
    for (const auto& Item : *Items)
    {
        const TSharedPtr<FJsonObject>* Obj = nullptr;
        FString Name;
        double S = 0, D = 0, F = 0;
        if (!Item->TryGetObject(Obj) || !(*Obj)->TryGetStringField(TEXT("name"), Name) || Name.Len() >= NAME_SIZE ||
            !(*Obj)->TryGetNumberField(TEXT("start"), S) || !(*Obj)->TryGetNumberField(TEXT("duration"), D) ||
            !(*Obj)->TryGetNumberField(TEXT("fade"), F) || !(S >= 0 && D >= 2 * F && F > 0)) return false;
        const Pulse P{FName(*Name), float(S), float(S + F), float(S + D - F), float(S + D)};
        if (P.Name.IsNone() || !FMath::IsFinite(P.End) || !(P.Start < P.Rise && P.Rise <= P.Fall && P.Fall < P.End) ||
            (R.Pulses.Num() && P.Start < R.Pulses.Last().End)) return false;
        R.Pulses.Add(P);
        R.Curves.FindOrAdd(P.Name);
    }
    return true;
}

template<class T> static T* Load(const FString& Package)
{
    const FString Path = Package + TEXT(".") + FPackageName::GetLongPackageAssetName(Package);
    auto* Asset = LoadObject<T>(nullptr, *Path, nullptr, LOAD_NoRedirects);
    return Asset && Asset->GetPathName() == Path && !Asset->GetOutermost()->HasAnyPackageFlags(PKG_Cooked) ? Asset : nullptr;
}

// Never resave a live package. The CLI publishes these candidates under the project lock.
static bool Stage(UObject* Asset, const FString& File)
{
    if (FPaths::FileExists(File)) return false;
    Asset->MarkPackageDirty();
    return UPackage::SavePackage(Asset->GetOutermost(), Asset, RF_Public | RF_Standalone, *File, GError, nullptr, false, true);
}

static bool Mapping(Recipe& R, USkeleton* Rig, bool AllowSave, const FString& File)
{
    // Loading a mesh can silently fill missing mappings in memory. Check and stage the rig first.
    bool Changed = false;
    for (auto& Pair : R.Curves)
    {
        const auto* Meta = Rig->GetCurveMetaData(Pair.Key);
        if (Meta && Meta->Type.bMorphtarget && Rig->GetSmartNameByName(USkeleton::AnimCurveMappingName, Pair.Key, Pair.Value)) continue;
        if (!AllowSave)
        {
            UE_LOG(LogDRGExpressions, Error, TEXT("Missing saved MorphTarget mapping for %s; authorize --update-skeleton on your own rig"), *Pair.Key.ToString());
            return false;
        }
        Rig->AddSmartNameAndModify(USkeleton::AnimCurveMappingName, Pair.Key, Pair.Value);
        Rig->AccumulateCurveMetaData(Pair.Key, false, true);
        Meta = Rig->GetCurveMetaData(Pair.Key);
        if (!Meta || !Meta->Type.bMorphtarget || !Rig->GetSmartNameByName(USkeleton::AnimCurveMappingName, Pair.Key, Pair.Value)) return false;
        Changed = true;
    }
    return !Changed || Stage(Rig, File);
}

static bool Deformer(USkeletalMesh* Model, FName Name)
{
    const auto* Shape = Model->FindMorphTarget(Name);
    const auto* Imported = Model->GetImportedModel();
    if (!Shape || !Shape->MorphLODModels.Num() || !Imported || !Imported->LODModels.Num()) return false;
    const auto& LOD = Imported->LODModels[0];
    const auto* Info = Model->GetLODInfo(0);
    const auto& Materials = Model->GetMaterials();
    const auto& Deltas = Shape->MorphLODModels[0].Vertices;
    TSet<int32> Slots;
    for (const auto& Delta : Deltas)
    {
        if (Delta.SourceIdx >= LOD.NumVertices || Delta.PositionDelta.ContainsNaN()) return false;
        if (Delta.PositionDelta.IsNearlyZero()) continue;
        const int32 Index = LOD.Sections.IndexOfByPredicate([&](const FSkelMeshSection& S) {
            return !S.bDisabled && Delta.SourceIdx >= S.BaseVertexIndex && Delta.SourceIdx < S.BaseVertexIndex + S.NumVertices;
        });
        if (Index == INDEX_NONE) continue;
        const int32 Slot = Info && Info->LODMaterialMap.IsValidIndex(Index) ? Info->LODMaterialMap[Index] : INDEX_NONE;
        Slots.Add(Slot == INDEX_NONE ? int32(LOD.Sections[Index].MaterialIndex) : Slot);
    }
    for (int32 Slot : Slots)
    {
        auto* Interface = Materials.IsValidIndex(Slot) ? Materials[Slot].MaterialInterface : nullptr;
        const auto* Base = Interface ? Interface->GetMaterial() : nullptr;
        if (!Base || !Base->GetUsageByFlag(MATUSAGE_MorphTargets))
        {
            UE_LOG(LogDRGExpressions, Error, TEXT("%s slot %d: enable Used with Morph Targets on the parent material"), *Name.ToString(), Slot);
            return false;
        }
    }
    return Slots.Num() != 0;
}

static bool Generate(const Recipe& R, UAnimSequence* Source, const FString& File)
{
    if (!DRGModkit::CanCreatePackage(R.Target)) return false;
    auto* Clip = DuplicateObject<UAnimSequence>(Source, CreatePackage(*R.Target), *FPackageName::GetLongPackageAssetName(R.Target));
    if (!Clip) return false;
    Clip->SetFlags(RF_Public | RF_Standalone);
    Clip->WaitOnExistingCompression();
    for (const auto& Pair : R.Curves)
    {
        if (Clip->RawCurveData.GetCurveData(Pair.Value.UID)) Clip->RawCurveData.DeleteCurveData(Pair.Value);
        if (!Clip->RawCurveData.AddCurveData(Pair.Value)) return false;
        auto& Curve = Clip->RawCurveData.FloatCurves.Last().FloatCurve;
        auto Key = [&](float At, float Value) {
            if (Curve.GetNumKeys() && Curve.GetLastKey().Time == At) return;
            auto& K = Curve.GetKey(Curve.AddKey(At, Value));
            K.InterpMode = RCIM_Cubic;
            K.TangentMode = RCTM_User;
            K.ArriveTangent = K.LeaveTangent = 0.f;
        };
        Key(0.f, 0.f);
        for (const auto& P : R.Pulses)
            if (P.Name == Pair.Key)
            {
                Key(P.Start, 0.f);
                Key(P.Rise, 1.f);
                Key(P.Fall, 1.f);
                Key(P.End, 0.f);
            }
        Key(Clip->SequenceLength, 0.f);
    }
    Clip->MarkRawDataAsModified();
    Clip->RequestSyncAnimRecompression();
    return Stage(Clip, File);
}

static bool SameNotify(const UObject* A, const UObject* B)
{
    if (!A || !B) return A == B;
    if (A->GetClass() != B->GetClass()) return false;
    for (TFieldIterator<FProperty> It(A->GetClass()); It; ++It)
        if (!It->HasAnyPropertyFlags(CPF_Transient | CPF_DuplicateTransient) && !It->Identical_InContainer(A, B, 0, PPF_DeepCompareInstances)) return false;
    return true;
}

static bool Preserved(const Recipe& R, UAnimSequence* Source, UAnimSequence* Clip)
{
    if (Source->SequenceLength != Clip->SequenceLength || Source->RateScale != Clip->RateScale ||
        Source->GetRawNumberOfFrames() != Clip->GetRawNumberOfFrames() || Source->GetAnimationTrackNames() != Clip->GetAnimationTrackNames() ||
        Source->GetRawAnimationData().Num() != Clip->GetRawAnimationData().Num() || Source->Notifies.Num() != Clip->Notifies.Num()) return false;
    for (int32 I = 0; I < Source->GetRawAnimationData().Num(); ++I)
    {
        const auto& A = Source->GetRawAnimationTrack(I);
        const auto& B = Clip->GetRawAnimationTrack(I);
        if (A.PosKeys != B.PosKeys || A.RotKeys != B.RotKeys || A.ScaleKeys != B.ScaleKeys) return false;
    }
    for (int32 I = 0; I < Source->Notifies.Num(); ++I)
    {
        const auto& A = Source->Notifies[I];
        const auto& B = Clip->Notifies[I];
        if (A.NotifyName != B.NotifyName || A.GetTriggerTime() != B.GetTriggerTime() || A.GetEndTriggerTime() != B.GetEndTriggerTime() ||
            A.TrackIndex != B.TrackIndex || A.NotifyTriggerChance != B.NotifyTriggerChance ||
            !SameNotify(A.Notify, B.Notify) || !SameNotify(A.NotifyStateClass, B.NotifyStateClass)) return false;
    }
    // Use the reflected curve structs to compare keys, tangents, extrapolation and flags.
    const auto* Tracks = FindFProperty<FStructProperty>(UAnimSequenceBase::StaticClass(), TEXT("RawCurveData"))->Struct;
    const auto* Floats = FindFProperty<FArrayProperty>(Tracks, TEXT("FloatCurves"));
    const auto* Transforms = FindFProperty<FArrayProperty>(Tracks, TEXT("TransformCurves"));
    if (!Transforms->Identical_InContainer(&Source->RawCurveData, &Clip->RawCurveData)) return false;
    int32 Count = R.Curves.Num();
    for (const auto& Original : Source->RawCurveData.FloatCurves)
    {
        if (R.Curves.Contains(Original.Name.DisplayName)) continue;
        const auto* Copy = Clip->RawCurveData.GetCurveData(Original.Name.UID);
        if (!Copy || !Floats->Inner->Identical(&Original, Copy)) return false;
        ++Count;
    }
    return Count == Clip->RawCurveData.FloatCurves.Num();
}

static bool Verify(const Recipe& R, UAnimSequence* Clip, USkeletalMesh* Model, const FString& File)
{
    if (Clip->OnlyUseRawData() || !Clip->IsCompressedDataValid() || !Clip->IsCurveCompressedDataValid()) return false;
    for (const auto& Pair : R.Curves)
        if (!Clip->HasCurveData(Pair.Value.UID, false) || !Clip->RawCurveData.GetCurveData(Pair.Value.UID)) return false;

    // Uniform samples measure neutral time. Separate exact samples cover even sub-frame fades.
    const float Length = Clip->SequenceLength;
    const int32 Samples = FMath::Max(FMath::CeilToInt(60.f * Length), 2 * (Clip->GetRawNumberOfFrames() - 1));
    int32 Neutral = 0, Index = 0;
    for (int32 I = 0; I < Samples; ++I)
    {
        const float T = Length * (I + .5f) / Samples;
        while (Index < R.Pulses.Num() && T >= R.Pulses[Index].End) ++Index;
        const Pulse* P = Index < R.Pulses.Num() && T >= R.Pulses[Index].Start ? &R.Pulses[Index] : nullptr;
        bool Rest = true;
        for (const auto& Pair : R.Curves)
        {
            float Expected = 0.f;
            if (P && P->Name == Pair.Key)
            {
                const float X = FMath::Min(1.f, FMath::Min((T - P->Start) / (P->Rise - P->Start), (P->End - T) / (P->End - P->Fall)));
                Expected = X * X * (3.f - 2.f * X);
            }
            const float V = Clip->EvaluateCurveData(Pair.Value.UID, T);
            if (!(V >= -.001f && V <= 1.001f) || !FMath::IsNearlyEqual(V, Expected, Expected > 0 ? .035f : .001f)) return false;
            if (V > .001f) Rest = false;
        }
        Neutral += Rest;
    }
    const double Fraction = double(Neutral) / Samples;
    if (Fraction < R.MinNeutral)
    {
        UE_LOG(LogDRGExpressions, Error, TEXT("Measured neutral fraction %.6f below %.6f"), Fraction, R.MinNeutral);
        return false;
    }
    TArray<TSharedPtr<FJsonValue>> Readings;
    Readings.Reserve((2 + 5 * R.Pulses.Num()) * R.Curves.Num());
    const bool Played = DRGChecks::InWorld([&](UWorld* World) {
        auto* Owner = World->SpawnActor<AActor>();
        if (!Owner) return false;
        auto* Player = NewObject<USkeletalMeshComponent>(Owner);
        Player->SetSkeletalMesh(Model);
        Player->RegisterComponent();
        Player->PlayAnimation(Clip, false);
        Player->Stop();
        auto Sample = [&](float At, FName Name, float Expected) {
            Player->SetPosition(At, false);
            Player->TickAnimation(0.f, false);
            Player->RefreshBoneTransforms();
            for (const auto& Pair : R.Curves)
            {
                float Weight = 0.f;
                for (const auto& Active : Player->ActiveMorphTargets)
                    if (Active.MorphTarget == Model->FindMorphTarget(Pair.Key))
                    {
                        if (!Player->MorphTargetWeights.IsValidIndex(Active.WeightIndex)) return false;
                        Weight = Player->MorphTargetWeights[Active.WeightIndex];
                    }
                const float Curve = Clip->EvaluateCurveData(Pair.Value.UID, At);
                const float Wanted = Name == Pair.Key ? Expected : 0.f;
                const float Tol = Wanted ? .035f : .001f;
                if (!FMath::IsNearlyEqual(Curve, Wanted, Tol) || !FMath::IsNearlyEqual(Weight, Wanted, Tol))
                {
                    UE_LOG(LogDRGExpressions, Error, TEXT("%s %.6fs: expected %.3f, compressed %.3f, mesh %.3f"), *Pair.Key.ToString(), At, Wanted, Curve, Weight);
                    return false;
                }
                if (Name == Pair.Key || Name.IsNone())
                {
                    auto Row = MakeShared<FJsonObject>();
                    Row->SetStringField(TEXT("name"), Pair.Key.ToString());
                    Row->SetNumberField(TEXT("seconds"), At);
                    Row->SetNumberField(TEXT("compressed"), Curve);
                    Row->SetNumberField(TEXT("meshWeight"), Weight);
                    Readings.Add(MakeShared<FJsonValueObject>(Row));
                }
            }
            return true;
        };
        if (!Sample(0.f, NAME_None, 0.f)) return false;
        for (const auto& P : R.Pulses)
            if (!Sample(P.Start, P.Name, 0.f) || !Sample((P.Start + P.Rise) * .5f, P.Name, .5f) ||
                !Sample((P.Rise + P.Fall) * .5f, P.Name, 1.f) || !Sample((P.Fall + P.End) * .5f, P.Name, .5f) ||
                !Sample(P.End, P.Name, 0.f)) return false;
        return Sample(Length, NAME_None, 0.f);
    });
    if (!Played) return false;
    auto Report = MakeShared<FJsonObject>();
    Report->SetStringField(TEXT("target"), R.Target);
    Report->SetNumberField(TEXT("seconds"), Length);
    Report->SetNumberField(TEXT("rateScale"), Clip->RateScale);
    Report->SetNumberField(TEXT("tracks"), Clip->GetRawAnimationData().Num());
    Report->SetNumberField(TEXT("notifies"), Clip->Notifies.Num());
    Report->SetNumberField(TEXT("otherCurves"), Clip->RawCurveData.FloatCurves.Num() - R.Curves.Num());
    Report->SetNumberField(TEXT("samples"), Samples);
    Report->SetNumberField(TEXT("neutral"), Fraction);
    Report->SetArrayField(TEXT("playback"), Readings);
    FString Text;
    return FJsonSerializer::Serialize(Report, TJsonWriterFactory<>::Create(&Text)) &&
        FFileHelper::SaveStringToFile(Text, *File, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM, &IFileManager::Get(), FILEWRITE_NoReplaceExisting);
}

// Disposable SDK regression input: a deforming engine test cube, one moving track,
// a notify and an unrelated curve. Save the rig before registering either morph.
static bool Fixture()
{
    const FString Root = TEXT("/Game/QAExpressions/");
    for (const TCHAR* Name : {TEXT("Rig"), TEXT("Body"), TEXT("Surface"), TEXT("Model")})
        if (!DRGModkit::CanCreatePackage(Root + Name)) return false;
    auto* Cube = Load<USkeletalMesh>(TEXT("/Engine/EngineMeshes/SkeletalCube"));
    if (!Cube || !Cube->GetSkeleton()) return false;
    auto* Rig = DuplicateObject<USkeleton>(Cube->GetSkeleton(), CreatePackage(*(Root + TEXT("Rig"))), TEXT("Rig"));
    FSmartName Aux;
    Rig->AddSmartNameAndModify(USkeleton::AnimCurveMappingName, TEXT("Aux"), Aux);
    if (!DRGModkit::Save(Rig)) return false;
    auto* Clip = NewObject<UAnimSequence>(CreatePackage(*(Root + TEXT("Body"))), TEXT("Body"), RF_Public | RF_Standalone);
    Clip->SetSkeleton(Rig);
    Clip->SetRawNumberOfFrame(61);
    Clip->SequenceLength = 2.f;
    Clip->RateScale = .75f;
    const int32 Track = Clip->AddNewRawTrack(Rig->GetReferenceSkeleton().GetBoneName(0));
    if (Track == INDEX_NONE || !Clip->RawCurveData.AddCurveData(Aux)) return false;
    auto& Keys = Clip->GetRawAnimationTrack(Track);
    Keys.RotKeys.Add(FQuat::Identity);
    Keys.ScaleKeys.Add(FVector::OneVector);
    for (int32 I = 0; I <= 60; ++I) Keys.PosKeys.Add(FVector(0, 0, I));
    Clip->RawCurveData.FloatCurves.Last().FloatCurve.AddKey(.25f, .3f);
    Clip->InitializeNotifyTrack();
    auto& Notify = Clip->Notifies.AddDefaulted_GetRef();
    Notify.NotifyName = TEXT("Beat");
    Notify.Link(Clip, .25f);
    Clip->PostProcessSequence();
    if (!DRGModkit::Save(Clip)) return false;
    auto* Material = NewObject<UMaterial>(CreatePackage(*(Root + TEXT("Surface"))), TEXT("Surface"), RF_Public | RF_Standalone);
    Material->bUsedWithSkeletalMesh = true;
    Material->bUsedWithMorphTargets = true;
    if (!DRGModkit::Save(Material)) return false;
    auto* Model = DuplicateObject<USkeletalMesh>(Cube, CreatePackage(*(Root + TEXT("Model"))), TEXT("Model"));
    Model->SetSkeleton(Rig);
    for (auto& Slot : Model->GetMaterials()) Slot.MaterialInterface = Material;
    const auto& Sections = Model->GetImportedModel()->LODModels[0].Sections;
    for (const TCHAR* Name : {TEXT("Lift"), TEXT("Pinch")})
    {
        auto* Shape = NewObject<UMorphTarget>(Model, Name);
        Shape->PopulateDeltas({{FVector(0, 0, 3), FVector::ZeroVector, 0}}, 0, Sections);
        if (!Model->RegisterMorphTarget(Shape, false)) return false;
    }
    Model->InvalidateDeriveDataCacheGUID();
    Model->InitMorphTargets();
    return DRGModkit::Save(Model);
}
}

int32 UDRGExpressionsCommandlet::Main(const FString& Params)
{
    using namespace DRGExpressions;
    if (FParse::Param(*Params, TEXT("Fixture"))) return Fixture() ? 0 : 1;
    const bool Check = FParse::Param(*Params, TEXT("Verify"));
    FString File;
    Recipe R;
    if (Check == FParse::Param(*Params, TEXT("Generate")) || !FParse::Value(*Params, TEXT("-Recipe="), File) || !Read(File, R)) return 1;
    const FString Dir = FPaths::GetPath(File);
    auto* Rig = Load<USkeleton>(R.Skeleton);
    if (!Rig || !Mapping(R, Rig, !Check && FParse::Param(*Params, TEXT("UpdateSkeleton")), Dir / TEXT("Rig.uasset"))) return 1;
    auto* Source = Load<UAnimSequence>(R.Source);
    auto* Model = Load<USkeletalMesh>(R.Mesh);
    if (!Source || !Model || Source->GetSkeleton() != Rig || Model->GetSkeleton() != Rig ||
        !Source->GetRawAnimationData().Num() || !(Source->SequenceLength >= R.Pulses.Last().End))
    {
        UE_LOG(LogDRGExpressions, Error, TEXT("Need an editable animation and mesh on %s; last expression ends at %.6fs"), *R.Skeleton, R.Pulses.Last().End);
        return 1;
    }
    if (R.Duration > 0 && FMath::Abs(double(Source->SequenceLength) - R.Duration) > .0001)
    {
        UE_LOG(LogDRGExpressions, Error, TEXT("Duration mismatch: source %.6fs, expected %.6fs"), Source->SequenceLength, R.Duration);
        return 1;
    }
    for (const auto& Pair : R.Curves)
        if (!Deformer(Model, Pair.Key))
        {
            UE_LOG(LogDRGExpressions, Error, TEXT("Need a usable LOD0 morph: %s"), *Pair.Key.ToString());
            return 1;
        }
    Source->WaitOnExistingCompression();
    if (!Check)
    {
        if (!Generate(R, Source, Dir / TEXT("Clip.uasset"))) return 1;
        UE_LOG(LogDRGExpressions, Display, TEXT("DRG_EXPRESSIONS_STAGED"));
        return 0;
    }
    auto* Clip = Load<UAnimSequence>(R.Target);
    if (!Clip || Clip->GetSkeleton() != Rig) return 1;
    Clip->WaitOnExistingCompression();
    if (!Preserved(R, Source, Clip) || !Verify(R, Clip, Model, Dir / TEXT("Measurements.json")))
    {
        UE_LOG(LogDRGExpressions, Error, TEXT("Animation preservation, compression or live playback failed: %s"), *R.Target);
        return 1;
    }
    UE_LOG(LogDRGExpressions, Display, TEXT("DRG_EXPRESSIONS_OK"));
    return 0;
}
