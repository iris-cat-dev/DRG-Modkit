#include "DRGHudCommandlet.h"
#include "Hud.h"
#include "Components/ActorComponent.h"
#include "FindInBlueprintManager.h"
#include "GameFramework/GameStateBase.h"
#include "GameFramework/Pawn.h"
#include "GameFramework/PlayerController.h"
#include "Misc/FileHelper.h"
#include "Misc/SecureHash.h"
#include "Serialization/JsonSerializer.h"

namespace DRGHud
{
using namespace DRGModkit;

static bool Identifier(const FString& Name, int32 Limit = 128)
{
    if (Name.IsEmpty() || Name.Len() > Limit) return false;
    for (int32 I = 0; I < Name.Len(); ++I)
    {
        const TCHAR C = Name[I];
        if ((C >= 'a' && C <= 'z') || (C >= 'A' && C <= 'Z')) continue;
        if (C == '_' || (I > 0 && C >= '0' && C <= '9')) continue;
        return false;
    }
    return true;
}

static bool Caption(const FString& Text)
{
    return !Text.TrimStartAndEnd().IsEmpty() && Text.Len() <= 128 && !Text.Contains(TEXT("\n")) && !Text.Contains(TEXT("\r"));
}

static bool SafeGetter(UFunction* Fn)
{
    return Fn && Fn->NumParms == 1 && Fn->GetReturnProperty() &&
        Fn->HasAllFunctionFlags(FUNC_Public | FUNC_BlueprintPure | FUNC_BlueprintCallable) &&
        !Fn->HasAnyFunctionFlags(FUNC_Static | FUNC_Delegate | FUNC_Net | FUNC_EditorOnly | FUNC_BlueprintAuthorityOnly) &&
        K2::CanUserKismetCallFunction(Fn) && !Fn->HasMetaData(TEXT("DeprecatedFunction")) &&
        !Fn->HasMetaData(TEXT("BlueprintProtected")) && !Fn->HasMetaData(TEXT("DevelopmentOnly")) && !Fn->HasMetaData(TEXT("Latent"));
}

static bool Resolve(Row& Line, const FString& Path, const FString& Member)
{
    FString Module, Name;
    if (!Path.Split(TEXT("."), &Module, &Name) || !Identifier(Name) || !Identifier(Member) ||
        (Module != TEXT("/Script/Engine") && Module != TEXT("/Script/FSD") && Module != TEXT("/Script/FSDEngine"))) return false;
    if (Module != TEXT("/Script/Engine") && !FModuleManager::Get().LoadModule(*Module.Mid(8))) return false;
    UClass* Class = Line.Target = FindObject<UClass>(nullptr, *Path);
    if (!Class || !Class->HasAnyClassFlags(CLASS_Native) || Class->HasAnyClassFlags(CLASS_Deprecated) ||
        !K2::IsAllowableBlueprintVariableType(Class) || Class->GetDefaultObject()->IsEditorOnly() ||
        !(Class->IsChildOf(APawn::StaticClass()) || Class->IsChildOf(APlayerController::StaticClass()) ||
          Class->IsChildOf(AGameStateBase::StaticClass()) || Class->IsChildOf(UActorComponent::StaticClass()))) return false;
    Line.Member = *Member;
    FProperty* P = FindFProperty<FProperty>(Class, Line.Member);
    if (P)
    {
        if (!P->HasAnyPropertyFlags(CPF_BlueprintVisible) ||
            P->HasAnyPropertyFlags(CPF_Protected | CPF_EditorOnly | CPF_Deprecated | CPF_BlueprintAuthorityOnly) ||
            P->HasMetaData(TEXT("BlueprintProtected")) || P->HasMetaData(TEXT("DeprecatedProperty"))) return false;
        const FString& Accessor = P->GetMetaData(TEXT("BlueprintGetter"));
        if (!Accessor.IsEmpty() && !SafeGetter(Class->FindFunctionByName(*Accessor))) return false;
    }
    else
    {
        UFunction* Fn = Class->FindFunctionByName(Line.Member);
        if (!SafeGetter(Fn)) return false;
        Line.Getter = true;
        P = Fn->GetReturnProperty();
    }
    Line.Scalar = P;
    if (P->ArrayDim != 1 || P->HasAnyPropertyFlags(CPF_ReferenceParm)) return false;
    if (auto* Byte = CastField<FByteProperty>(P)) return !Byte->Enum;
    return P->IsA<FBoolProperty>() || P->IsA<FFloatProperty>() || P->IsA<FIntProperty>() || P->IsA<FInt64Property>();
}

static bool Parse(Recipe& Mod, const FString& Entry)
{
    FString Source, Kind, Scene, Style, Anchor;
    TSharedPtr<FJsonObject> Object;
    const TArray<TSharedPtr<FJsonValue>>* Rows = nullptr;
    const FString File = FPaths::ProjectDir() / TEXT("Mods") / (Mod.Id + TEXT(".json"));
    auto String = [&](const TCHAR* Key, FString& Out)
    {
        return Object->HasTypedField<EJson::String>(Key) && Object->TryGetStringField(Key, Out);
    };
    double Scale = 0, Avoid = 0;
    if (!FFileHelper::LoadFileToString(Source, *File) || !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Source), Object) ||
        !Object.IsValid() || !String(TEXT("generator"), Kind) || !Kind.Equals(TEXT("hud"), ESearchCase::CaseSensitive) ||
        !String(TEXT("entry"), Scene) || !Scene.Equals(Entry, ESearchCase::CaseSensitive) ||
        !String(TEXT("style"), Style) || (Style != TEXT("native") && Style != TEXT("overlay")) ||
        !String(TEXT("anchor"), Anchor) || (Anchor != TEXT("left") && Anchor != TEXT("right")) ||
        !String(TEXT("title"), Mod.Title) || !Caption(Mod.Title) ||
        !Object->TryGetNumberField(TEXT("scale"), Scale) || !(Scale >= .5 && Scale <= 2.) ||
        !Object->TryGetNumberField(TEXT("avoid"), Avoid) || !(Avoid >= .18 && Avoid <= .55) ||
        !Object->TryGetArrayField(TEXT("rows"), Rows) || Rows->Num() < 1 || Rows->Num() > 8) return false;
    Mod.Native = Style == TEXT("native");
    Mod.Right = Anchor == TEXT("right");
    Mod.Scale = float(Scale);
    Mod.Avoid = float(Avoid);
    const FString Root = TEXT("/Game/") + Mod.Id + TEXT("/");
    Mod.EntryPath = Root + Entry;
    Mod.PanelPath = Root + TEXT("WBP_HudPanel");
    Mod.Fingerprint = FMD5::HashBytes(reinterpret_cast<const uint8*>(*Source), Source.Len() * sizeof(TCHAR));
    Mod.Rows.Reserve(Rows->Num());
    for (const auto& Item : *Rows)
    {
        const TSharedPtr<FJsonObject>* Data = nullptr;
        FString Target, Member;
        Row& Line = Mod.Rows.AddDefaulted_GetRef();
        if (!Item->TryGetObject(Data) || !(*Data)->TryGetStringField(TEXT("label"), Line.Label) || !Caption(Line.Label) ||
            !(*Data)->TryGetStringField(TEXT("target"), Target) || !(*Data)->TryGetStringField(TEXT("member"), Member) ||
            !Resolve(Line, Target, Member))
        {
            UE_LOG(LogTemp, Error, TEXT("HUD row %d: %s.%s must be a readable scalar or pure zero-argument getter on a local Pawn, Pawn component, controller or GameState"), Mod.Rows.Num(), *Target, *Member);
            return false;
        }
        const FString Suffix = FString::FromInt(Mod.Rows.Num());
        Line.Source = *(TEXT("HudSource") + Suffix);
        Line.Present = *(TEXT("HudPresent") + Suffix);
        Line.Reading = *(TEXT("HudReading") + Suffix);
        Line.Line = *(TEXT("HudLine") + Suffix);
        Line.Caption = *(TEXT("HudCaption") + Suffix);
        Line.ValueBlock = *(TEXT("HudValue") + Suffix);
    }
    return true;
}
}

int32 UDRGHudCommandlet::Main(const FString& Params)
{
    using namespace DRGHud;
    Recipe Mod;
    FString Entry;
    if (!FParse::Value(*Params, TEXT("ModId="), Mod.Id) || !Identifier(Mod.Id, 40) || Mod.Id[0] == '_' ||
        !FParse::Value(*Params, TEXT("Entry="), Entry) || (!Entry.Equals(TEXT("InitCave"), ESearchCase::CaseSensitive) &&
        !Entry.Equals(TEXT("InitSpacerig"), ESearchCase::CaseSensitive)) || !Parse(Mod, Entry))
    {
        UE_LOG(LogTemp, Error, TEXT("Invalid HUD recipe or arguments: -ModId=ID -Entry=InitCave|InitSpacerig [-Verify]"));
        return 1;
    }
    FFindInBlueprintSearchManager::Get();
    const bool Check = FParse::Param(*Params, TEXT("Verify"));
    if (Mod.Native && (!FModuleManager::Get().LoadModule(TEXT("FSD")) || !Declarations(Mod, Check))) return 1;
    if (Check ? !Verify(Mod) : !Generate(Mod)) return 1;
    UE_LOG(LogTemp, Display, TEXT("%s %s"), Check ? TEXT("DRG_HUD_OK") : TEXT("DRG_HUD_GENERATED"), *Mod.Id);
    return 0;
}
