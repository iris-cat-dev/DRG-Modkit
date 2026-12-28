#include "DRGVerification.h"
#include "DRGChecks.h"
#include "Engine/Blueprint.h"
#include "Engine/World.h"
#include "GameFramework/Actor.h"
#include "Misc/FileHelper.h"
#include "Serialization/JsonWriter.h"
#include "TimerManager.h"
#include "UObject/StrongObjectPtr.h"

namespace DRGVerification
{
static bool Identifier(const FString& Value, int32 Limit)
{
    if (Value.IsEmpty() || Value.Len() > Limit || !FChar::IsAlpha(Value[0])) return false;
    for (TCHAR C : Value) if (!FChar::IsAlnum(C) && C != '_') return false;
    return true;
}

static bool Request(const FString& Params, FString& Id, FString& Verifier, FString& Run)
{
    FGuid Nonce;
    return FParse::Param(*Params, TEXT("Verify")) &&
        FParse::Value(*Params, TEXT("-ModId="), Id) && Identifier(Id, 40) &&
        FParse::Value(*Params, TEXT("-Verifier="), Verifier) && Identifier(Verifier, 128) &&
        FParse::Value(*Params, TEXT("-DRGProof="), Run) &&
        FGuid::ParseExact(Run, EGuidFormats::Digits, Nonce) && Nonce.IsValid();
}

bool Write(const FString& Params, const FString& ModId, std::initializer_list<Check> Checks)
{
    bool Passed = Checks.size() != 0;
    for (const Check& Item : Checks)
    {
        if (!Item.Name || !*Item.Name) return false;
        if (!Item.Passed)
        {
            UE_LOG(LogTemp, Error, TEXT("SDK check failed: %s"), Item.Name);
            Passed = false;
        }
    }
    if (!Params.Contains(TEXT("-DRGProof="))) return Passed;
    FString Id, Verifier, Run;
    if (!Request(Params, Id, Verifier, Run) || !Id.Equals(ModId, ESearchCase::CaseSensitive)) return false;

    FString Json;
    auto Writer = TJsonWriterFactory<>::Create(&Json);
    Writer->WriteObjectStart();
    Writer->WriteValue(TEXT("mod"), Id);
    Writer->WriteValue(TEXT("commandlet"), Verifier);
    Writer->WriteValue(TEXT("run"), Run);
    Writer->WriteArrayStart(TEXT("checks"));
    for (const Check& Item : Checks)
    {
        Writer->WriteObjectStart();
        Writer->WriteValue(TEXT("name"), FString(Item.Name));
        Writer->WriteValue(TEXT("passed"), Item.Passed);
        Writer->WriteObjectEnd();
    }
    Writer->WriteArrayEnd();
    Writer->WriteObjectEnd();
    // The launcher owns the fresh directory; the commandlet cannot choose a path.
    const FString Path = FPaths::ProjectSavedDir() / TEXT("Modkit") / Id / TEXT("Verification") / Run / TEXT("Checks.json");
    return Writer->Close() && FFileHelper::SaveStringToFile(Json, *Path,
        FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM, &IFileManager::Get(), FILEWRITE_NoReplaceExisting) && Passed;
}
}

int32 UDRGVerificationCommandlet::Main(const FString& Params)
{
    FString Id, Verifier, Run;
    if (!GUsingNullRHI || !DRGVerification::Request(Params, Id, Verifier, Run)) return 1;
    const FString Path = TEXT("/Script/DRGModkitEditor.") + Verifier + TEXT("Commandlet");
    UClass* Type = FindObject<UClass>(nullptr, *Path);
    if (!Type || !Type->GetPathName().Equals(Path, ESearchCase::CaseSensitive) ||
        !Type->IsChildOf(UCommandlet::StaticClass()) || !Type->HasAnyClassFlags(CLASS_Native) ||
        Type->HasAnyClassFlags(CLASS_Abstract | CLASS_Deprecated) || !Type->GetBoolMetaData(TEXT("DRGVerification")))
    {
        UE_LOG(LogTemp, Error, TEXT("Not an opted-in SDK verification commandlet: %s"), *Path);
        return 1;
    }
    // Rebuild the entire parameter list; never forward arbitrary switches or omit -Verify.
    const FString Args = FString::Printf(TEXT("-Verify -nullrhi -ModId=%s -Verifier=%s -DRGProof=%s"), *Id, *Verifier, *Run);
    TStrongObjectPtr<UCommandlet> Target(NewObject<UCommandlet>(GetTransientPackage(), Type));
    return Target->Main(Args);
}

int32 UDRGCheckHitsCommandlet::Main(const FString& Params)
{
    FString Id;
    if (!FParse::Param(*Params, TEXT("Verify")) || !FParse::Value(*Params, TEXT("-ModId="), Id) ||
        !Id.Equals(TEXT("QAHits"), ESearchCase::CaseSensitive)) return 1;
    auto* BP = LoadObject<UBlueprint>(nullptr, TEXT("/Game/QAHits/InitCave.InitCave"));
    if (!BP || BP->Status == BS_Error || !BP->GeneratedClass || BP->ParentClass != AActor::StaticClass()) return 1;
    auto* Refresh = FindFProperty<FStructProperty>(BP->GeneratedClass, "WatchTimer");
    auto* Save = FindFProperty<FStructProperty>(BP->GeneratedClass, "WatchSaveTimer");
    if (!Refresh || !Save || Refresh->Struct != FTimerHandle::StaticStruct() || Save->Struct != Refresh->Struct) return 1;
    bool Started = false, Released = false;
    const bool Ran = DRGChecks::InWorld([&](UWorld* World)
    {
        auto* Actor = World->SpawnActor<AActor>(BP->GeneratedClass);
        if (!Actor) return false;
        if (!Actor->HasActorBegunPlay()) Actor->DispatchBeginPlay();
        auto& Timers = World->GetTimerManager();
        const auto First = *Refresh->ContainerPtrToValuePtr<FTimerHandle>(Actor);
        const auto Second = *Save->ContainerPtrToValuePtr<FTimerHandle>(Actor);
        Started = First != Second && Timers.TimerExists(First) && Timers.TimerExists(Second);
        Actor->RouteEndPlay(EEndPlayReason::LevelTransition);
        Released = !Timers.TimerExists(First) && !Timers.TimerExists(Second);
        return true;
    });
    return DRGVerification::Write(Params, Id, {{TEXT("BeginPlay timers"), Ran && Started},
        {TEXT("EndPlay release"), Ran && Released}}) ? 0 : 1;
}
