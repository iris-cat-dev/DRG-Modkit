#include "DRGHub.h"
#include "Blueprint/UserWidget.h"
#include "Components/Button.h"
#include "Components/CheckBox.h"
#include "Components/ComboBoxString.h"
#include "Components/InputComponent.h"
#include "Components/InputKeySelector.h"
#include "Components/Slider.h"
#include "Engine/GameInstance.h"
#include "Engine/LatentActionManager.h"
#include "Engine/LocalPlayer.h"
#include "Engine/World.h"
#include "Framework/Application/SlateApplication.h"
#include "Interfaces/ISlateNullRendererModule.h"
#include "Interfaces/ISlateRHIRendererModule.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/SaveGame.h"
#include "ImageUtils.h"
#include "Misc/PackageName.h"
#include "Misc/ScopeExit.h"
#include "Slate/WidgetRenderer.h"

namespace DRGHub
{
using namespace DRGModkit;

static UObject* Object(UObject* Owner, FName Name)
{
    auto* Field = FindFProperty<FObjectPropertyBase>(Owner->GetClass(), Name);
    return Field ? Field->GetObjectPropertyValue_InContainer(Owner) : nullptr;
}

static void Run(UObject* Target, FName Name, void* Params = nullptr)
{
    Target->ProcessEvent(Target->FindFunctionChecked(Name), Params);
}

static bool Fail(const TCHAR* Why)
{
    UE_LOG(LogTemp, Error, TEXT("Hub verification failed: %s"), Why);
    return false;
}

static UClass* Reload(const FString& Path)
{
    const FString ObjectPath = Path + TEXT(".") + FPackageName::GetLongPackageAssetName(Path);
    UBlueprint* BP = LoadObject<UBlueprint>(nullptr, *ObjectPath);
    return BP && BP->Status != BS_Error ? BP->GeneratedClass : nullptr;
}

static bool CheckPage(UUserWidget* Page, AActor* Actor, const FString& Slot)
{
    FText Label;
    Run(Page, "GetPageInfo", &Label);
    bool Stretch = false;
    Run(Page, "GetContainerMode", &Stretch);
    if (Label.IsEmpty() || !Stretch) return Fail(TEXT("page metadata"));
    auto* Check = Cast<UCheckBox>(Page->GetWidgetFromName("ShowBox"));
    auto* Alpha = Cast<USlider>(Page->GetWidgetFromName("AlphaSlider"));
    auto* Colors = Cast<UComboBoxString>(Page->GetWidgetFromName("ColorMenu"));
    auto* Key = Cast<UInputKeySelector>(Page->GetWidgetFromName("ReplayKey"));
    auto* Commit = Cast<UButton>(Page->GetWidgetFromName("SaveButton"));
    auto* Reset = Cast<UButton>(Page->GetWidgetFromName("ResetButton"));
    if (!Check || !Alpha || !Colors || !Key || !Commit || !Reset || !Check->IsChecked() ||
        Colors->GetOptionCount() != 3 || Colors->GetSelectedIndex() != 0 || Object(Page, "LocalEntry") != Actor)
        return Fail(TEXT("widget initialization or initial values"));
    if (FParse::Param(FCommandLine::Get(), TEXT("HubPreview")))
    {
        FWidgetRenderer Preview(false);
        auto* Texture = Preview.DrawWidget(Page->TakeWidget(), FVector2D(600, 440));
        const FString ModName = FPaths::GetCleanFilename(FPackageName::GetLongPackagePath(Actor->GetClass()->GetOutermost()->GetName()));
        const FString File = FPaths::ProjectSavedDir() / TEXT("Modkit") / ModName / TEXT("HubPreview.png");
        TUniquePtr<FArchive> Output(IFileManager::Get().CreateFileWriter(*File));
        if (!Texture || !Output || !FImageUtils::ExportRenderTarget2DAsPNG(Texture, *Output)) return Fail(TEXT("preview render"));
    }
    Check->SetIsChecked(false);
    Alpha->SetValue(.48f);
    Colors->SetSelectedIndex(1);
    Key->SetSelectedKey(FInputChord(EKeys::F7));
    auto* OldBanner = Object(Actor, "Banner");
    Commit->OnClicked.Broadcast();
    if (Object(Actor, "Banner") != OldBanner || !Game::DoesSaveGameExist(Slot, 0)) return Fail(TEXT("disable and save"));
    UObject* Previous = Object(Actor, "Preferences");
    Run(Actor, "LoadPreferences");
    Run(Page, "ReadPreferences");
    if (Previous == Object(Actor, "Preferences") || Check->IsChecked() || !FMath::IsNearlyEqual(Alpha->GetValue(), .48f) ||
        Colors->GetSelectedIndex() != 1 || Key->SelectedKey.Key != EKeys::F7) return Fail(TEXT("SaveGame round trip"));
    Check->SetIsChecked(true);
    Commit->OnClicked.Broadcast();
    auto* Visible = Cast<UUserWidget>(Object(Actor, "Banner"));
    if (!Visible || OldBanner == Visible || !FMath::IsNearlyEqual(Visible->GetRenderOpacity(), .48f) ||
        !FMath::IsNearlyEqual(Visible->ColorAndOpacity.R, .42f)) return Fail(TEXT("immediate application of saved style"));
    auto* Input = Actor->FindComponentByClass<UInputComponent>();
    if (!Input) return Fail(TEXT("local input not enabled"));
    const auto* Binding = Input->KeyBindings.FindByPredicate([](const FInputKeyBinding& KeyBind) {
        return KeyBind.Chord.Key == EKeys::AnyKey && KeyBind.KeyEvent == IE_Pressed;
    });
    if (!Binding || Binding->bConsumeInput) return Fail(TEXT("missing or consuming key binding"));
    Binding->KeyDelegate.Execute(EKeys::F6);
    if (Object(Actor, "Banner") != Visible) return Fail(TEXT("unrelated key replayed banner"));
    Binding->KeyDelegate.Execute(EKeys::F7);
    if (Object(Actor, "Banner") == Visible) return Fail(TEXT("configured key did not replay banner"));
    Reset->OnClicked.Broadcast();
    Run(Actor, "LoadPreferences");
    Run(Page, "ReadPreferences");
    if (!Check->IsChecked() || Alpha->GetValue() != 1.f || Colors->GetSelectedIndex() != 0 ||
        Key->SelectedKey.Key.IsValid()) return Fail(TEXT("reset did not persist"));
    auto* ResetBanner = Object(Actor, "Banner");
    Binding->KeyDelegate.Execute(EKeys::F7);
    if (Object(Actor, "Banner") != ResetBanner) return Fail(TEXT("reset kept stale binding"));
    return true;
}

bool Verify(const Recipe& Mod)
{
    // Commandlets do not create Slate. UMG builds the actual Slate tree even without a viewport.
    if (!FSlateApplication::IsInitialized())
    {
        FSlateApplication::Create();
        auto& Modules = FModuleManager::Get();
        auto Renderer = GUsingNullRHI
            ? Modules.LoadModuleChecked<ISlateNullRendererModule>("SlateNullRenderer").CreateSlateNullRenderer()
            : Modules.LoadModuleChecked<ISlateRHIRendererModule>("SlateRHIRenderer").CreateSlateRHIRenderer();
        FSlateApplication::Get().InitializeRenderer(Renderer);
    }
    FEditorScriptExecutionGuard Guard;
    auto* Instance = NewObject<UGameInstance>(GEngine);
    Instance->InitializeStandalone(TEXT("DRGHubCheck"));
    UWorld* World = Instance->GetWorld();
    World->InitializeActorsForPlay(FURL());
    auto* Entry = Reload(Mod.ActorPath);
    if (!Entry || !Entry->IsChildOf(AActor::StaticClass())) return Fail(TEXT("entry class"));
    AActor* Actor = World->SpawnActor<AActor>(Entry);
    auto* SlotField = FindFProperty<FStrProperty>(Entry, "PreferenceSlot");
    auto* Host = FindFProperty<FStrProperty>(Entry, "HostClassPath");
    if (!Actor || !SlotField || !Host || SlotField->GetPropertyValue_InContainer(Actor) != Mod.Slot ||
        Host->GetPropertyValue_InContainer(Actor) != TEXT("/Game/ModHub/Mod_ModHub.Mod_ModHub_C")) return Fail(TEXT("host or slot path"));
    const FString Slot = TEXT("DRGHubQA_") + FGuid::NewGuid().ToString();
    SlotField->SetPropertyValue_InContainer(Actor, Slot);
    ON_SCOPE_EXIT { if (Game::DoesSaveGameExist(Slot, 0)) Game::DeleteGameInSlot(Slot, 0); };
    auto Step = [&]() {
        auto& Latent = World->GetLatentActionManager();
        Latent.BeginFrame();
        Latent.ProcessLatentActions(Actor, .3f);
    };
    Run(Actor, "ReceiveBeginPlay");
    Step();
    if (Object(Actor, "Banner")) return Fail(TEXT("started before player"));
    auto* PC = World->SpawnActor<APlayerController>();
    auto* Player = NewObject<ULocalPlayer>(GEngine);
    Instance->AddLocalPlayer(Player, 0);
    PC->SetPlayer(Player);
    if (Game::GetPlayerController(World, 0) != PC || !PC->IsLocalController()) return Fail(TEXT("local player setup"));
    Step();
    auto* ModAPI = Reload(TEXT("/Game/_ModHub/IHubMod"));
    auto* PageAPI = Reload(TEXT("/Game/_ModHub/IHubPageWidget"));
    if (!ModAPI || !PageAPI) return Fail(TEXT("interface declarations"));
    TArray<AActor*> Actors;
    Game::GetAllActorsWithInterface(World, ModAPI, Actors);
    if (!Object(Actor, "Preferences")) return Fail(TEXT("default settings after delayed player"));
    if (!Object(Actor, "Banner")) return Fail(TEXT("no standalone greeting"));
    if (Actors.Num() != 0) return Fail(TEXT("registered without Hub"));
    // Simulate the host class becoming resident. The actual discovery, BP calls, controls and save are real.
    Host->SetPropertyValue_InContainer(Actor, Entry->GetPathName());
    Step();
    Run(Actor, "AttachHub");
    Game::GetAllActorsWithInterface(World, ModAPI, Actors);
    if (Actors.Num() != 1) return Fail(TEXT("expected exactly one discoverable bridge after two attaches"));
    struct { FText Title, Author, Version; } Info;
    Run(Actors[0], "GetModInfo", &Info);
    if (Info.Title.ToString() != Mod.Title || Info.Author.ToString() != Mod.Author || Info.Version.ToString() != Mod.Version)
        return Fail(TEXT("mod metadata"));
    TArray<FScriptInterface> First, Second;
    Run(Actors[0], "GetModPages", &First);
    Run(Actors[0], "GetModPages", &Second);
    auto* Page = First.Num() == 1 ? Cast<UUserWidget>(First[0].GetObject()) : nullptr;
    if (!Page || !Page->GetClass()->ImplementsInterface(PageAPI) || Second.Num() != 1 || Second[0].GetObject() != Page)
        return Fail(TEXT("page missing, duplicated, or does not implement IHubPageWidget"));
    if (!CheckPage(Page, Actor, Slot)) return false;
    UE_LOG(LogTemp, Display, TEXT("DRG_HUB_OK standalone, late discovery, one actor/page, controls, SaveGame, live update, reset"));
    return true;
}
}
