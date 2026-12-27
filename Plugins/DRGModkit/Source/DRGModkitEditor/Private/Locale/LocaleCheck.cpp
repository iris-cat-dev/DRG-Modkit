#include "DRGLocale.h"
#include "Blueprint/UserWidget.h"
#include "Components/TextBlock.h"
#include "Engine/Engine.h"
#include "Engine/GameInstance.h"
#include "Engine/LatentActionManager.h"
#include "Engine/LocalPlayer.h"
#include "Engine/World.h"
#include "Framework/Application/SlateApplication.h"
#include "GameFramework/PlayerController.h"
#include "Interfaces/ISlateNullRendererModule.h"
#include "Internationalization/Internationalization.h"
#include "Internationalization/TextLocalizationManager.h"
#include "Misc/PackageName.h"
#include "Misc/ScopeExit.h"

namespace DRGLocale
{
static bool Matches(const FPolyglotTextData& Saved, const FPolyglotTextData& Expected)
{
    if (Saved.GetCategory() != ELocalizedTextSourceCategory::Game || Saved.IsMinimalPatch() ||
        !Saved.GetNativeCulture().Equals(TEXT("en"), ESearchCase::CaseSensitive) ||
        !Saved.GetNamespace().Equals(Expected.GetNamespace(), ESearchCase::CaseSensitive) ||
        !Saved.GetKey().Equals(Expected.GetKey(), ESearchCase::CaseSensitive) ||
        !Saved.GetNativeString().Equals(Expected.GetNativeString(), ESearchCase::CaseSensitive)) return false;
    const auto Cultures = Expected.GetLocalizedCultures();
    if (Saved.GetLocalizedCultures().Num() != Cultures.Num()) return false;
    for (const auto& Name : Cultures)
    {
        FString Actual, Translation;
        if (!Saved.GetLocalizedString(Name, Actual) || !Expected.GetLocalizedString(Name, Translation) ||
            !Actual.Equals(Translation, ESearchCase::CaseSensitive)) return false;
    }
    return true;
}

static bool CheckLanguages(const Recipe& Mod, const TArray<FText>& Registered, UTextBlock* Label)
{
    auto& Manager = FTextLocalizationManager::Get();
    ON_SCOPE_EXIT { Manager.DisableGameLocalizationPreview(); };
    // Change the display strings of the original live FTexts, not freshly converted copies.
    for (int32 Step = 1; Step <= Mod.Cultures.Num(); ++Step)
    {
        const auto& Culture = Mod.Cultures[Step % Mod.Cultures.Num()];
        const auto Priority = FInternationalization::Get().GetPrioritizedCultureNames(Culture);
        if (!Priority.Contains(Culture))
        {
            UE_LOG(LogTemp, Error, TEXT("UE does not resolve the locale column %s"), *Culture);
            return false;
        }
        Manager.EnableGameLocalizationPreview(Culture);
        for (int32 I = 0; I < Mod.Rows.Num(); ++I)
        {
            const auto& Row = Mod.Rows[I];
            FString Translation;
            for (const auto& Candidate : Priority)
                if (Row.GetLocalizedString(Candidate, Translation)) break;
            const auto& Expected = Translation.IsEmpty() ? Row.GetNativeString() : Translation;
            if (!Registered[I].ToString().Equals(Expected, ESearchCase::CaseSensitive))
            {
                UE_LOG(LogTemp, Error, TEXT("Wrong live translation: %s / %s"), *Row.GetKey(), *Culture);
                return false;
            }
        }
        if (Label && !Label->GetText().IdenticalTo(Registered.Last())) return false;
        UE_LOG(LogTemp, Display, TEXT("DRG_LOCALE_CULTURE %s %d live FTexts"), *Culture, Registered.Num());
    }
    return true;
}

static bool Exercise(UWorld* World, UClass* Class, const Recipe& Mod)
{
    const auto* Defaults = Table(Class->GetDefaultObject());
    auto* Index = FindFProperty<FIntProperty>(Class, "LocaleIndex");
    auto* Result = FindFProperty<FTextProperty>(Class, "RegisteredText");
    auto* Panel = FindFProperty<FObjectProperty>(Class, "LocalePanel");
    if (!Defaults || Defaults->Num() != Mod.Rows.Num() || !Index || !Result || (Panel != nullptr) != !Mod.PreviewPath.IsEmpty())
        return false;
    for (int32 I = 0; I < Defaults->Num(); ++I)
        if (!Matches((*Defaults)[I], Mod.Rows[I])) return false;
    auto* Actor = World->SpawnActor<AActor>(Class);
    if (!Actor) return false;
    if (!Actor->HasActorBegunPlay()) Actor->DispatchBeginPlay();
    if (Index->GetPropertyValue_InContainer(Actor) != Mod.Rows.Num()) return false;
    TArray<FText> Registered;
    Registered.Reserve(Mod.Rows.Num());
    for (const auto& Row : Mod.Rows)
    {
        FText Text;
        if (!FText::FindText(Row.GetNamespace(), Row.GetKey(), Text, &Row.GetNativeString())) return false;
        Registered.Add(MoveTemp(Text));
    }
    if (!Result->ContainerPtrToValuePtr<FText>(Actor)->IdenticalTo(Registered.Last())) return false;
    if (!Panel) return CheckLanguages(Mod, Registered, nullptr);

    auto& Actions = World->GetLatentActionManager();
    if (Actions.GetNumActionsForObject(Actor) != 1) return false;
    auto* PC = World->SpawnActor<APlayerController>();
    if (!PC) return false;
    auto* Local = NewObject<ULocalPlayer>(GEngine);
    World->GetGameInstance()->AddLocalPlayer(Local, 0);
    PC->SetPlayer(Local);
    Actions.BeginFrame();
    Actions.ProcessLatentActions(Actor, .3f);
    auto* Widget = Cast<UUserWidget>(Panel->GetObjectPropertyValue_InContainer(Actor));
    if (!Widget || Widget->GetClass()->GetOutermost()->GetName() != Mod.PreviewPath || Widget->bIsFocusable ||
        Widget->GetVisibility() != ESlateVisibility::HitTestInvisible || Widget->GetOwningPlayer() != PC) return false;
    auto* Label = Cast<UTextBlock>(Widget->GetWidgetFromName("LocaleCaption"));
    if (!Label || !CheckLanguages(Mod, Registered, Label)) return false;
    Actions.BeginFrame();
    Actions.ProcessLatentActions(Actor, 8.1f);
    return !Panel->GetObjectPropertyValue_InContainer(Actor) && !Actions.GetNumActionsForObject(Actor);
}

bool Verify(const FString& Path, const Recipe& Mod)
{
    auto* BP = LoadObject<UBlueprint>(nullptr, *(Path + TEXT(".") + FPackageName::GetLongPackageAssetName(Path)));
    UClass* Class = BP ? BP->GeneratedClass : nullptr;
    auto* Begin = Class ? Class->FindFunctionByName("ReceiveBeginPlay") : nullptr;
    if (!Begin || !Begin->Script.Num() || BP->Status == BS_Error || BP->ParentClass != AActor::StaticClass()) return false;
    if (!Mod.PreviewPath.IsEmpty() && !FSlateApplication::IsInitialized())
    {
        FSlateApplication::Create();
        auto& Renderer = FModuleManager::LoadModuleChecked<ISlateNullRendererModule>("SlateNullRenderer");
        FSlateApplication::Get().InitializeRenderer(Renderer.CreateSlateNullRenderer());
    }
    FEditorScriptExecutionGuard Guard;
    auto* Instance = NewObject<UGameInstance>(GEngine);
    Instance->InitializeStandalone(TEXT("DRGLocaleCheck"));
    auto* World = Instance->GetWorld();
    World->InitializeActorsForPlay(FURL());
    const bool Passed = Exercise(World, Class, Mod);
    Instance->Shutdown();
    World->DestroyWorld(false);
    GEngine->DestroyWorldContext(World);
    World->MarkObjectsPendingKill();
    if (!Passed) UE_LOG(LogTemp, Error, TEXT("%s: locale defaults, runtime registration or preview mismatch"), *Path);
    return Passed;
}
}
