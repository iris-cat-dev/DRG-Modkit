#include "Presentation/Presentation.h"
#include "Animation/AnimSequence.h"
#include "Animation/Skeleton.h"
#include "Engine/SkeletalMesh.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "ReferenceSkeleton.h"
#include "Serialization/JsonSerializer.h"
#include "UObject/MetaData.h"
#include "UObject/Package.h"

DEFINE_LOG_CATEGORY_STATIC(LogDRGMotion, Log, All);

namespace DRGPresentation
{
namespace Motion
{
using FValues = TArray<TSharedPtr<FJsonValue>>;
static const FName Marker(TEXT("DRGModkitVirtual"));

struct FBone
{
    FName Name;
    int32 Parent;
    FRawAnimSequenceTrack Keys;
};

struct FInput
{
    int32 Frames;
    float Length;
    TArray<FBone> Bones;
    int32 Tracks = 0;
};

static bool Integer(const FJsonObject& Object, const TCHAR* Key, int32 Low, int32 High, int32& Result)
{
    double Value = 0;
    if (!Object.HasTypedField<EJson::Number>(Key) || !Object.TryGetNumberField(Key, Value) ||
        !FMath::IsFinite(Value) || Value < Low || Value > High || int32(Value) != Value) return false;
    Result = int32(Value);
    return true;
}

static bool ValidName(const FString& Text)
{
    return !Text.IsEmpty() && Text.Len() < NAME_SIZE && FCString::Strlen(*Text) == Text.Len() &&
        !FChar::IsWhitespace(Text[0]) && !FChar::IsWhitespace(Text[Text.Len()-1]) && !Text.Equals(TEXT("None"), ESearchCase::IgnoreCase);
}

static bool Settings(const FRecipe& R, FString& File, FString& Rig)
{
    const TSharedPtr<FJsonObject>* Object = nullptr;
    if (!R.Data->TryGetObjectField(TEXT("animation"), Object)) return false;
    const FJsonObject& Config = **Object;
    FString Slot = TEXT("DefaultSlot");
    auto String = [&](const TCHAR* Key, FString& Value)
    {
        return !Config.HasField(Key) || (Config.HasTypedField<EJson::String>(Key) && Config.TryGetStringField(Key, Value));
    };
    if (!String(TEXT("source"), File) || !File.EndsWith(TEXT(".json")) || !String(TEXT("rig"), Rig) ||
        !String(TEXT("slot"), Slot) || !ValidName(Slot)) return false;
    auto Number = [&](const TCHAR* Key, float Minimum)
    {
        double Value = 0;
        return !Config.HasField(Key) || (Config.HasTypedField<EJson::Number>(Key) && Config.TryGetNumberField(Key, Value) &&
            FMath::IsFinite(Value) && Value >= Minimum && Value <= MAX_flt);
    };
    if (!Number(TEXT("rate"), MIN_flt) || !Number(TEXT("blendIn"), 0.f) || !Number(TEXT("blendOut"), 0.f)) return false;
    File = FPaths::ConvertRelativePathToFull(FPaths::ConvertRelativePathToFull(FPaths::ProjectDir()), MoveTemp(File));
    if (!Rig.StartsWith(TEXT("/Game/"), ESearchCase::CaseSensitive) || Rig.StartsWith(R.Package(TEXT(""))) ||
        Rig.Len() >= NAME_SIZE || Rig.Find(TEXT("/"), ESearchCase::CaseSensitive, ESearchDir::FromStart, 6) == INDEX_NONE || Rig.Contains(TEXT("//")) ||
        !FPackageName::IsValidLongPackageName(Rig) || !FPaths::ValidatePath(Rig)) return false;
    for (TCHAR C : Rig)
        if (!FChar::IsAlnum(C) && C != '_' && C != '-' && C != '+' && C != '/') return false;
    const FString Leaf = FPackageName::GetLongPackageAssetName(Rig);
    return Rig.Len() + Leaf.Len() + 1 < NAME_SIZE && ValidName(Leaf) && FName(*Leaf) != FName(NAME_PackageMetaData) &&
        FPackageName::IsValidObjectPath(Rig + TEXT(".") + Leaf);
}

static bool Decode(const float* Key, FVector& V)
{
    V = FVector(Key[0], Key[1], Key[2]);
    return FMath::IsFinite(V.SizeSquared());
}

static bool Decode(const float* Key, FQuat& Q)
{
    Q = FQuat(Key[0], Key[1], Key[2], Key[3]);
    if (!Q.IsNormalized()) return false;
    Q.Normalize();
    return true;
}

template<typename T>
static bool ReadChannel(const FJsonObject& Row, const TCHAR* Field, int32 Frames, TArray<T>& Keys)
{
    const FValues* Values = nullptr;
    constexpr int32 Width = TIsSame<T, FQuat>::Value ? 4 : 3;
    if (!Row.TryGetArrayField(Field, Values) || (Values->Num() != Width && Values->Num() != Frames * Width)) return false;
    Keys.Reserve(Values->Num() / Width);
    for (int32 Index = 0; Index < Values->Num(); Index += Width)
    {
        float Key[Width];
        for (int32 Component = 0; Component < Width; ++Component)
        {
            const auto& Scalar = (*Values)[Index + Component];
            if (Scalar->Type != EJson::Number) return false;
            const double Number = Scalar->AsNumber();
            if (!FMath::IsFinite(Number) || FMath::Abs(Number) > MAX_flt) return false;
            Key[Component] = float(Number);
        }
        if (!Decode(Key, Keys.AddDefaulted_GetRef())) return false;
    }
    return true;
}

static bool Read(const FString& File, FInput& Input)
{
    FString Source;
    TSharedPtr<FJsonObject> Data;
    if (!FFileHelper::LoadFileToString(Source, *File) ||
        !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Source), Data) || !Data.IsValid()) return false;
    Source.Empty();
    const FValues* Rows = nullptr;
    double Fps = 0;
    if (!Integer(*Data, TEXT("frames"), 2, MAX_uint16, Input.Frames) || !Data->HasTypedField<EJson::Number>(TEXT("fps")) ||
        !Data->TryGetNumberField(TEXT("fps"), Fps) || !FMath::IsFinite(Fps) || Fps <= 0 ||
        !Data->TryGetArrayField(TEXT("rig"), Rows) || !Rows->Num() || Rows->Num() > MAX_uint16) return false;
    const double Length = (Input.Frames - 1) / Fps;
    if (Length < SMALL_NUMBER || Length > MAX_flt) return false;
    Input.Length = float(Length);
    Input.Bones.Reserve(Rows->Num());
    TSet<FName> Names;
    Names.Reserve(Rows->Num());
    for (int32 Index = 0; Index < Rows->Num(); ++Index)
    {
        const auto& Value = (*Rows)[Index];
        if (Value->Type != EJson::Object) return false;
        const FJsonObject& Row = *Value->AsObject();
        FString Name;
        FBone& Bone = Input.Bones.AddDefaulted_GetRef();
        if (!Row.HasTypedField<EJson::String>(TEXT("bone")) || !Row.TryGetStringField(TEXT("bone"), Name) ||
            !ValidName(Name) || !Integer(Row, TEXT("parent"), Index ? 0 : -1, Index-1, Bone.Parent))
        {
            UE_LOG(LogDRGMotion, Error, TEXT("rig[%d]: expected bone name and preceding parent (-1 for the root)"), Index);
            return false;
        }
        Bone.Name = FName(*Name);
        bool Duplicate;
        Names.Add(Bone.Name, &Duplicate);
        if (Duplicate)
        {
            UE_LOG(LogDRGMotion, Error, TEXT("rig[%d]: duplicate bone %s"), Index, *Name);
            return false;
        }
        if (!Row.HasField(TEXT("p")) && !Row.HasField(TEXT("q")) && !Row.HasField(TEXT("s"))) continue;
        FRawAnimSequenceTrack& Keys = Bone.Keys;
        if (!ReadChannel(Row, TEXT("p"), Input.Frames, Keys.PosKeys) ||
            !ReadChannel(Row, TEXT("q"), Input.Frames, Keys.RotKeys) ||
            (Row.HasField(TEXT("s")) && !ReadChannel(Row, TEXT("s"), Input.Frames, Keys.ScaleKeys)))
        {
            UE_LOG(LogDRGMotion, Error, TEXT("rig[%d] %s: expected one or %d finite p, unit q and optional s keys"), Index, *Name, Input.Frames);
            return false;
        }
        if (!Keys.ScaleKeys.Num()) Keys.ScaleKeys.Add(FVector::OneVector);
        ++Input.Tracks;
    }
    return Input.Tracks > 0;
}

static bool Vacant(const FString& Path)
{
    if (!CanCreatePackage(Path)) return false;
    const FString Base = FPackageName::LongPackageNameToFilename(Path);
    return !FPaths::DirectoryExists(Base + FPackageName::GetAssetPackageExtension()) &&
        !FPaths::FileExists(Base + TEXT(".uexp")) && !FPaths::FileExists(Base + TEXT(".ubulk")) &&
        !FPaths::FileExists(Base + TEXT(".uptnl"));
}

template<typename T>
static T* Existing(const FString& Path)
{
    const FString Name = FPackageName::GetLongPackageAssetName(Path);
    UPackage* Package = LoadPackage(nullptr, *Path, LOAD_NoRedirects);
    T* Asset = Package ? FindObjectFast<T>(Package, *Name) : nullptr;
    return Asset && Asset->GetClass() == T::StaticClass() && Asset->HasAllFlags(RF_Public | RF_Standalone) &&
        Asset->GetPathName().Equals(Path + TEXT(".") + Name, ESearchCase::CaseSensitive) ? Asset : nullptr;
}

static USkeleton* Skeleton(const FString& Path, const FInput& Input, bool Verify)
{
    USkeleton* Rig;
    const bool Exists = FPackageName::DoesPackageExist(Path);
    if (Exists)
    {
        Rig = Existing<USkeleton>(Path);
        UMetaData* Meta = Rig ? FindObjectFast<UMetaData>(Rig->GetOutermost(), FName(NAME_PackageMetaData)) : nullptr;
        const FString* Tag = Meta ? Meta->RootMetaDataMap.Find(Marker) : nullptr;
        if (!Tag || *Tag != TEXT("1") || Meta->GetValue(Rig, Marker) != TEXT("1")) return nullptr;
    }
    else
    {
        if (Verify || !Vacant(Path)) return nullptr;
        UPackage* Package = CreatePackage(*Path);
        Rig = NewObject<USkeleton>(Package, *FPackageName::GetLongPackageAssetName(Path), RF_Public | RF_Standalone);
        // Only the ordered hierarchy is shared. A clip's first frame is not a bind pose.
        USkeletalMesh* Mesh = NewObject<USkeletalMesh>(GetTransientPackage(), NAME_None, RF_Transient);
        {
            FReferenceSkeletonModifier Builder(Mesh->GetRefSkeleton(), Rig);
            for (const FBone& Bone : Input.Bones)
                Builder.Add(FMeshBoneInfo(Bone.Name, Bone.Name.ToString(), Bone.Parent), FTransform::Identity);
        }
        if (!Rig->MergeAllBonesToBoneTree(Mesh)) return nullptr;
        UMetaData* Meta = Package->GetMetaData();
        Meta->RootMetaDataMap.Add(Marker, TEXT("1"));
        Meta->SetValue(Rig, Marker, TEXT("1"));
    }
    // Compressed tracks use bone indices: a longer matching declaration is fine; never reorder or extend it in place.
    const FReferenceSkeleton& Ref = Rig->GetReferenceSkeleton();
    for (int32 Index = 0; Index < Input.Bones.Num(); ++Index)
    {
        const FBone& Bone = Input.Bones[Index];
        // Old declarations may omit the unanimated tail. Every animated index must still exist.
        if (Exists && Index >= Ref.GetRawBoneNum() && !Bone.Keys.PosKeys.Num()) continue;
        if (Ref.FindRawBoneIndex(Bone.Name) != Index || Ref.GetParentIndex(Index) != Bone.Parent)
        {
            UE_LOG(LogDRGMotion, Error, TEXT("%s: incompatible bone %s at %d; use the same complete ordered rig for all clips"),
                *Path, *Bone.Name.ToString(), Index);
            return nullptr;
        }
    }
    return (Exists || Save(Rig)) ? Rig : nullptr;
}

template<typename T>
static bool MatchingKeys(const TArray<T>& Raw, const TArray<T>& Input)
{
    // PostProcessSequence may collapse near-constant channels to the first key.
    if (Raw.Num() != 1 && Raw.Num() != Input.Num()) return false;
    for (int32 Index = 0; Index < Input.Num(); ++Index)
        if (!Raw[Raw.Num() == 1 ? 0 : Index].Equals(Input[Index], 0.001f)) return false;
    return true;
}

static bool Check(UAnimSequence* Clip, USkeleton* Rig, const FInput& Input)
{
    if (!Clip || Clip->GetSkeleton() != Rig || Clip->GetRawNumberOfFrames() != Input.Frames ||
        Clip->SequenceLength != Input.Length || Clip->GetRawAnimationData().Num() != Input.Tracks ||
        Clip->GetAnimationTrackNames().Num() != Input.Tracks || Clip->GetRawTrackToSkeletonMapTable().Num() != Input.Tracks) return false;
    Clip->WaitOnExistingCompression();
    if (!Clip->IsCompressedDataValid() || Clip->GetCompressedTrackToSkeletonMapTable().Num() != Input.Tracks) return false;
    int32 Track = 0;
    for (int32 Index = 0; Index < Input.Bones.Num(); ++Index)
    {
        const FBone& Bone = Input.Bones[Index];
        if (!Bone.Keys.PosKeys.Num()) continue;
        const FRawAnimSequenceTrack& Raw = Clip->GetRawAnimationTrack(Track);
        if (Clip->GetAnimationTrackNames()[Track] != Bone.Name || Clip->GetRawTrackToSkeletonMapTable()[Track].BoneTreeIndex != Index ||
            Clip->GetCompressedTrackToSkeletonMapTable()[Track].BoneTreeIndex != Index || !MatchingKeys(Raw.PosKeys, Bone.Keys.PosKeys) ||
            !MatchingKeys(Raw.RotKeys, Bone.Keys.RotKeys)) return false;
        if (Raw.ScaleKeys.Num())
        {
            if (!MatchingKeys(Raw.ScaleKeys, Bone.Keys.ScaleKeys)) return false;
        }
        else // UE removes identity scales from the entire sequence.
            for (const FVector& Scale : Bone.Keys.ScaleKeys)
                if (!Scale.Equals(FVector::OneVector, 0.001f)) return false;
        for (float Time : {0.f, Input.Length * 0.5f, Input.Length})
        {
            FTransform Sample = FTransform::Identity;
            Clip->GetBoneTransform(Sample, Track, Time, false);
            if (!Sample.IsValid()) return false;
        }
        ++Track;
    }
    return Track == Input.Tracks;
}
}

bool Animation(FRecipe& R, bool Verify)
{
    if (!R.Data->HasField(TEXT("animation"))) return true;
    FString File, RigPath = TEXT("/Game/CharacterStructure/Rig/3P_Dwarf_Rig_Skeleton");
    Motion::FInput Input;
    if (!Motion::Settings(R, File, RigPath) || !Motion::Read(File, Input))
    {
        UE_LOG(LogDRGMotion, Error, TEXT("Invalid animation settings, duration, hierarchy or tracks: %s"), *File);
        return false;
    }
    const FString Path = R.Package(TEXT("A_Motion"));
    if (!Verify && !Motion::Vacant(Path)) return false;
    USkeleton* Rig = Motion::Skeleton(RigPath, Input, Verify);
    if (!Rig)
    {
        UE_LOG(LogDRGMotion, Error, TEXT("Missing or conflicting virtual skeleton: %s (will not replace)"), *RigPath);
        return false;
    }
    if (Verify)
    {
        R.Clip = Motion::Existing<UAnimSequence>(Path);
        if (!Motion::Check(R.Clip, Rig, Input))
        {
            UE_LOG(LogDRGMotion, Error, TEXT("Animation reload, track mapping or sample mismatch: %s"), *Path);
            return false;
        }
    }
    else
    {
        R.Clip = NewObject<UAnimSequence>(CreatePackage(*Path), TEXT("A_Motion"), RF_Public | RF_Standalone);
        R.Clip->SetSkeleton(Rig);
        R.Clip->SetRawNumberOfFrame(Input.Frames);
        R.Clip->SequenceLength = Input.Length;
        for (Motion::FBone& Bone : Input.Bones)
        {
            if (!Bone.Keys.PosKeys.Num()) continue;
            const int32 Track = R.Clip->AddNewRawTrack(Bone.Name);
            if (Track == INDEX_NONE) return false;
            R.Clip->GetRawAnimationTrack(Track) = MoveTemp(Bone.Keys);
        }
        R.Clip->PostProcessSequence();
        if (!Save(R.Clip)) return false;
    }
    UE_LOG(LogDRGMotion, Display, TEXT("%s %s: rig=%s bones=%d tracks=%d frames=%d seconds=%g"),
        Verify ? TEXT("Verified") : TEXT("Generated"), *Path, *RigPath, Input.Bones.Num(), Input.Tracks, Input.Frames, Input.Length);
    return true;
}
}
