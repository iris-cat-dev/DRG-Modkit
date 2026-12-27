#include "DRGWatchCommandlet.h"
#include "Watch.h"
#include "Components/ActorComponent.h"
#include "FindInBlueprintManager.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Serialization/JsonSerializer.h"

DEFINE_LOG_CATEGORY_STATIC(LogDRGWatch, Log, All);

namespace DRGWatch
{
using namespace DRGModkit;

static bool Identifier(const FString& Text, int32 Limit = NAME_SIZE - 1)
{
    if (Text.IsEmpty() || Text.Len() > Limit) return false;
    for (int32 Index = 0; Index < Text.Len(); ++Index)
    {
        const TCHAR C = Text[Index];
        if ((C >= 'a' && C <= 'z') || (C >= 'A' && C <= 'Z')) continue;
        if (!Index || (C != '_' && !(C >= '0' && C <= '9'))) return false;
    }
    return true;
}

static bool ScalarType(FProperty* P)
{
    if (!P || P->ArrayDim != 1 || P->HasAnyPropertyFlags(CPF_ReferenceParm)) return false;
    if (auto* Byte = CastField<FByteProperty>(P)) return !Byte->Enum;
    return P->IsA<FBoolProperty>() || P->IsA<FFloatProperty>() || P->IsA<FIntProperty>() || P->IsA<FInt64Property>();
}

static bool SafeGetter(UFunction* Fn)
{
    return Fn && Fn->NumParms == 1 && ScalarType(Fn->GetReturnProperty()) &&
        Fn->HasAllFunctionFlags(FUNC_Public | FUNC_BlueprintPure | FUNC_BlueprintCallable) &&
        !Fn->HasAnyFunctionFlags(FUNC_Static | FUNC_Delegate | FUNC_Net | FUNC_EditorOnly | FUNC_BlueprintAuthorityOnly) &&
        K2::CanUserKismetCallFunction(Fn) && !Fn->HasMetaData(TEXT("DeprecatedFunction")) &&
        !Fn->HasMetaData(TEXT("BlueprintProtected")) && !Fn->HasMetaData(TEXT("DevelopmentOnly")) &&
        !Fn->HasMetaData(TEXT("Latent"));
}

static bool Readable(FProperty* Field, EPropertyFlags Access)
{
    return Field && Field->HasAnyPropertyFlags(Access) &&
        !Field->HasAnyPropertyFlags(CPF_Protected | CPF_EditorOnly | CPF_Deprecated | CPF_BlueprintAuthorityOnly) &&
        !Field->HasMetaData(TEXT("BlueprintProtected")) && !Field->HasMetaData(TEXT("DeprecatedProperty"));
}

static bool ResolveMember(Recipe& Mod)
{
    Mod.Scalar = FindFProperty<FProperty>(Mod.Target, Mod.Member);
    if (Mod.Scalar)
    {
        if (!Readable(Mod.Scalar, CPF_BlueprintVisible) || !ScalarType(Mod.Scalar)) return false;
        // The variable-get compiler silently expands BlueprintGetter metadata to a call.
        const FString& Accessor = Mod.Scalar->GetMetaData(TEXT("BlueprintGetter"));
        return Accessor.IsEmpty() || SafeGetter(Mod.Target->FindFunctionByName(*Accessor));
    }
    Mod.Getter = Mod.Target->FindFunctionByName(Mod.Member);
    if (!SafeGetter(Mod.Getter)) return false;
    Mod.Scalar = Mod.Getter->GetReturnProperty();
    return true;
}

static bool ResolveTarget(const FString& Path, Recipe& Mod)
{
    FString Module, ClassName;
    if (!Path.Split(TEXT("."), &Module, &ClassName) || !Identifier(ClassName) ||
        (Module != TEXT("/Script/Engine") && Module != TEXT("/Script/FSD") && Module != TEXT("/Script/FSDEngine")))
        return false;
    if (Module != TEXT("/Script/Engine") && !FModuleManager::Get().LoadModule(*Module.Mid(8))) return false;
    Mod.Target = FindObject<UClass>(nullptr, *Path);
    return Mod.Target && Mod.Target->HasAnyClassFlags(CLASS_Native) && !Mod.Target->HasAnyClassFlags(CLASS_Deprecated) &&
        (Mod.Target->IsChildOf(AActor::StaticClass()) || Mod.Target->IsChildOf(UActorComponent::StaticClass())) &&
        K2::IsAllowableBlueprintVariableType(Mod.Target) && !Mod.Target->GetDefaultObject()->IsEditorOnly();
}

static bool ReadSource(const TSharedPtr<FJsonObject>& Object, Recipe& Mod, bool& Capture)
{
    FString Target, Member, Event;
    auto String = [&](const TCHAR* Key, FString& Out)
    {
        return Object->HasTypedField<EJson::String>(Key) && Object->TryGetStringField(Key, Out);
    };
    if (!String(TEXT("target"), Target) || !String(TEXT("member"), Member) || !Identifier(Member) ||
        (Object->HasField(TEXT("event")) && (!String(TEXT("event"), Event) || !Identifier(Event))) ||
        (Object->HasField(TEXT("capture")) && (!Object->HasTypedField<EJson::Boolean>(TEXT("capture")) ||
            !Object->TryGetBoolField(TEXT("capture"), Capture))) || (Capture && Event.IsEmpty()))
    {
        UE_LOG(LogDRGWatch, Error, TEXT("Expected target, member and optional event; capture requires an event"));
        return false;
    }
    if (!ResolveTarget(Target, Mod))
    {
        UE_LOG(LogDRGWatch, Error, TEXT("%s: expected a native Engine, FSD or FSDEngine blueprint Actor or ActorComponent class"), *Target);
        return false;
    }
    Mod.Member = *Member;
    if (!ResolveMember(Mod))
    {
        UE_LOG(LogDRGWatch, Error, TEXT("%s.%s: expected a BlueprintVisible field or parameterless BlueprintPure getter (bool, byte, int, int64, float)"), *Target, *Member);
        return false;
    }
    if (!Event.IsEmpty())
    {
        Mod.Event = FindFProperty<FMulticastDelegateProperty>(Mod.Target, *Event);
        if (!Readable(Mod.Event, CPF_BlueprintAssignable) || !Mod.Event->SignatureFunction)
        {
            UE_LOG(LogDRGWatch, Error, TEXT("%s.%s: expected an accessible BlueprintAssignable delegate"), *Target, *Event);
            return false;
        }
    }
    return true;
}

static bool ReadRecipe(const FString& Id, const FString& Entry, TArray<Recipe>& Sources)
{
    const FString File = FPaths::ProjectDir() / TEXT("Mods") / (Id + TEXT(".json"));
    FString Source, Kind, Scene;
    TSharedPtr<FJsonObject> Object;
    if (!FFileHelper::LoadFileToString(Source, *File) || !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Source), Object) ||
        !Object.IsValid() || !Object->TryGetStringField(TEXT("generator"), Kind) ||
        !Object->TryGetStringField(TEXT("entry"), Scene) || !Scene.Equals(Entry, ESearchCase::CaseSensitive)) return false;
    const FString Root = TEXT("/Game/") + Id + TEXT("/");
    const bool Trace = Kind.Equals(TEXT("trace"), ESearchCase::CaseSensitive);
    const TArray<TSharedPtr<FJsonValue>>* Items = nullptr;
    if (Trace)
    {
        if (!Object->TryGetArrayField(TEXT("sources"), Items) || Items->Num() < 2 || Items->Num() > 8) return false;
    }
    else if (!Kind.Equals(TEXT("watch"), ESearchCase::CaseSensitive)) return false;
    const int32 Count = Trace ? Items->Num() : 1;
    Sources.Reserve(Count);
    for (int32 Index = 0; Index < Count; ++Index)
    {
        if (Trace && (*Items)[Index]->Type != EJson::Object) return false;
        const auto& Config = Trace ? (*Items)[Index]->AsObject() : Object;
        Recipe& Mod = Sources.AddDefaulted_GetRef();
        Mod.Id = Id;
        Mod.EntryPath = Root + Entry;
        bool Capture = Trace;
        if (Trace)
        {
            if (Config->Values.Num() != 4 || Config->HasField(TEXT("capture")) ||
                !Config->TryGetStringField(TEXT("name"), Mod.Alias) || !Identifier(Mod.Alias, 40)) return false;
            Mod.Prefix = FString::Printf(TEXT("T%d"), Index);
        }
        else Mod.PanelPath = Root + TEXT("WBP_Watch");
        if (!ReadSource(Config, Mod, Capture)) return false;
        for (int32 Other = 0; Other < Index; ++Other)
        {
            const auto& Prev = Sources[Other];
            if (Prev.Alias == Mod.Alias || (Prev.Target == Mod.Target && Prev.Event == Mod.Event)) return false;
        }
        if (Capture)
        {
            Mod.RecordPath = Root + (Trace ? TEXT("SG_Trace") : TEXT("SG_WatchEvents"));
            DescribeCapture(Mod);
        }
    }
    return true;
}
}

int32 UDRGWatchCommandlet::Main(const FString& Params)
{
    using namespace DRGWatch;
    FString Id, Entry;
    if (!FParse::Value(*Params, TEXT("ModId="), Id) || !Identifier(Id, 40) || !FParse::Value(*Params, TEXT("Entry="), Entry) ||
        (!Entry.Equals(TEXT("InitCave"), ESearchCase::CaseSensitive) && !Entry.Equals(TEXT("InitSpacerig"), ESearchCase::CaseSensitive)))
    {
        UE_LOG(LogDRGWatch, Error, TEXT("Expected -ModId=[A-Za-z][A-Za-z0-9_]{0,39} -Entry=InitCave|InitSpacerig [-Verify]"));
        return 1;
    }
    TArray<Recipe> Sources;
    if (!ReadRecipe(Id, Entry, Sources))
    {
        UE_LOG(LogDRGWatch, Error, TEXT("Invalid watch or trace recipe: %s"), *Id);
        return 1;
    }
    const Recipe& Mod = Sources[0];
    FFindInBlueprintSearchManager::Get();
    if (!Mod.Prefix.IsEmpty())
    {
        const bool Checking = FParse::Param(*Params, TEXT("Verify"));
        if (!(Checking ? VerifyTrace(Sources) : GenerateTrace(Sources))) return 1;
        UE_LOG(LogDRGWatch, Display, TEXT("%s %s sources=%d"), Checking ? TEXT("DRG_TRACE_OK") : TEXT("DRG_TRACE_GENERATED"),
            *Mod.EntryPath, Sources.Num());
        return 0;
    }
    if (FParse::Param(*Params, TEXT("Verify")))
    {
        if (!Verify(Mod)) return 1;
        UE_LOG(LogDRGWatch, Display, TEXT("DRG_WATCH_OK %s %s"), *Mod.EntryPath, *Mod.Title());
        return 0;
    }
    if (!Generate(Mod)) return 1;
    UE_LOG(LogDRGWatch, Display, TEXT("DRG_WATCH_GENERATED %s %s"), *Mod.EntryPath, *Mod.PanelPath);
    return 0;
}
