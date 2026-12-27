#include "Hud.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintGeneratedClass.h"
#include "Blueprint/WidgetBlueprintLibrary.h"
#include "Blueprint/WidgetTree.h"
#include "Components/CanvasPanel.h"
#include "Components/CanvasPanelSlot.h"
#include "Components/SizeBox.h"
#include "Components/TextBlock.h"
#include "Engine/Engine.h"
#include "Engine/GameInstance.h"
#include "Engine/LocalPlayer.h"
#include "Engine/UserInterfaceSettings.h"
#include "Engine/World.h"
#include "Framework/Application/SlateApplication.h"
#include "GameFramework/Pawn.h"
#include "GameFramework/PlayerController.h"
#include "ImageUtils.h"
#include "Interfaces/ISlateNullRendererModule.h"
#include "Interfaces/ISlateRHIRendererModule.h"
#include "Misc/App.h"
#include "Misc/PackageName.h"
#include "Slate/WidgetRenderer.h"
#include "TimerManager.h"
#include "UObject/MetaData.h"
#include "UObject/TextProperty.h"
#include "WidgetBlueprint.h"
#include "Widgets/Layout/SDPIScaler.h"

namespace DRGHud
{
static bool Fail(const TCHAR* Reason)
{
    UE_LOG(LogTemp, Error, TEXT("HUD check failed: %s"), Reason);
    return false;
}

static bool CheckTree(UWidgetTree* Tree, const Recipe& Mod)
{
    auto* Root = Tree ? Cast<UCanvasPanel>(Tree->RootWidget) : nullptr;
    if (!Root || Root->GetVisibility() != ESlateVisibility::HitTestInvisible || Root->GetChildrenCount() != 1) return false;
    auto* Lane = Cast<UCanvasPanelSlot>(Root->GetChildAt(0)->Slot);
    auto* Title = Tree->FindWidget<UTextBlock>("HudTitle");
    if (!Lane || Lane->GetAnchors() != Mod.Area() || Lane->GetOffsets() != FMargin(0.f) || !Title ||
        Title->GetText().ToString() != Mod.Title || !Tree->FindWidget<USizeBox>("HudCard")) return false;
    for (const auto& Line : Mod.Rows)
    {
        auto* Caption = Tree->FindWidget<UTextBlock>(Line.Caption);
        if (!Caption || Caption->GetText().ToString() != Line.Label || !Tree->FindWidget<USizeBox>(Line.Line) ||
            !Tree->FindWidget<UTextBlock>(Line.ValueBlock)) return false;
    }
    return true;
}

static bool CheckGraph(UBlueprint* BP, UClass* Panel, const Recipe& Mod)
{
    if (!BP || BP->Status == BS_Error || BP->ParentClass != AActor::StaticClass() || !BP->GeneratedClass) return false;
    auto* Meta = FindObjectFast<UMetaData>(BP->GetOutermost(), FName(NAME_PackageMetaData));
    if (!Meta || Meta->GetValue(BP, TEXT("DRGModkitHudRecipe")) != Mod.Fingerprint) return false;
    UClass* Class = BP->GeneratedClass;
    auto* Widget = FindFProperty<FObjectPropertyBase>(Class, "HudPanel");
    auto* Graph = FBlueprintEditorUtils::FindEventGraph(BP);
    if (!Graph || !Widget || Widget->PropertyClass != Panel || !FindFProperty<FStructProperty>(Class, "HudTimer")) return false;
    static const FName Events[] = {"ReceiveBeginPlay", "ReceiveEndPlay", "HudRefresh", "HudMount", "HudSample", "HudPaint", "HudDetach"};
    for (FName Name : Events)
    {
        UFunction* Fn = Class->FindFunctionByName(Name);
        if (!Fn || Fn->Script.Num() == 0) return false;
    }
    TSet<FName> Calls, Fields;
    for (auto* Node : Graph->Nodes)
    {
        if (auto* Call = Cast<UK2Node_CallFunction>(Node)) Calls.Add(Call->GetFunctionName());
        if (auto* Field = Cast<UK2Node_VariableGet>(Node)) Fields.Add(Field->VariableReference.GetMemberName());
    }
    for (const auto& Line : Mod.Rows)
    {
        auto* Field = FindFProperty<FObjectPropertyBase>(Class, Line.Source);
        if (!Field || Field->PropertyClass != Line.Target || !FindFProperty<FBoolProperty>(Class, Line.Present) ||
            !FindFProperty<FTextProperty>(Class, Line.Reading) || !(Line.Getter ? Calls : Fields).Contains(Line.Member)) return false;
    }
    if (!Calls.Contains("RemoveFromParent") || Calls.Contains("AddToViewport") == Mod.Native ||
        Calls.Contains("AddChildToCanvas") != Mod.Native) return false;
    if (!Mod.Native) return true;
    auto* Group = FindFProperty<FObjectPropertyBase>(Class, "HudGroup");
    auto* Main = FindFProperty<FObjectPropertyBase>(Class, "HudMain");
    return Main && Main->PropertyClass == Mod.MainClass && Group && Group->GetObjectPropertyValue_InContainer(Class->GetDefaultObject()) == Mod.Group &&
        Fields.Contains("AllCameraModes") && Calls.Contains("GetHUDWidget") && Calls.Contains("GetHUDVisible") && Calls.Contains("IsGroupVisible");
}

static bool Preview(const Recipe& Mod, UUserWidget* Screen)
{
    const TCHAR* Params = FCommandLine::Get();
    if (!FParse::Param(Params, TEXT("Preview"))) return true;
    if (GUsingNullRHI || !FApp::CanEverRender()) return Fail(TEXT("preview needs -AllowCommandletRendering, not -nullrhi"));
    FIntPoint Size(1920, 1080);
    FParse::Value(Params, TEXT("HudWidth="), Size.X);
    FParse::Value(Params, TEXT("HudHeight="), Size.Y);
    if (Size.X < 640 || Size.X > 4096 || Size.Y < 360 || Size.Y > 2160) return Fail(TEXT("preview dimensions"));
    const float DPI = GetDefault<UUserInterfaceSettings>()->GetDPIScaleBasedOnSize(Size);
    auto Slate = SNew(SDPIScaler).DPIScale(DPI)[Screen->TakeWidget()];
    FWidgetRenderer Renderer(false);
    auto* Target = Renderer.DrawWidget(Slate, FVector2D(Size));
    const FString Folder = FPaths::ProjectSavedDir() / TEXT("Modkit") / Mod.Id;
    if (!Target || !IFileManager::Get().MakeDirectory(*Folder, true)) return Fail(TEXT("render target or preview directory"));
    const FString Path = Folder / TEXT("HudPreview.png");
    TUniquePtr<FArchive> File(IFileManager::Get().CreateFileWriter(*Path));
    if (!File || !FImageUtils::ExportRenderTarget2DAsPNG(Target, *File) || !File->Close()) return Fail(TEXT("write preview PNG"));
    UE_LOG(LogTemp, Display, TEXT("HUD SDK fixtures, %dx%d DPI=%g: %s"), Size.X, Size.Y, DPI, *Path);
    return true;
}

static bool Exercise(UWorld* World, UClass* Entry, const Recipe& Mod)
{
    auto* Actor = World->SpawnActor<AActor>(Entry);
    if (!Actor || World->GetFirstPlayerController()) return Fail(TEXT("standalone entry"));
    if (!Actor->HasActorBegunPlay()) Actor->DispatchBeginPlay();
    auto Object = [&](FName Name) { return FindFieldChecked<FObjectPropertyBase>(Entry, Name)->GetObjectPropertyValue_InContainer(Actor); };
    auto SetBool = [&](FName Name, bool Value) { FindFieldChecked<FBoolProperty>(Entry, Name)->SetPropertyValue_InContainer(Actor, Value); };
    auto Invoke = [&](FName Name) { Actor->ProcessEvent(Entry->FindFunctionByName(Name), nullptr); };
    auto& Timers = World->GetTimerManager();
    auto Tick = [&](float Delta) { ++GFrameCounter; Timers.Tick(Delta); };
    const auto Handle = *FindFieldChecked<FStructProperty>(Entry, "HudTimer")->ContainerPtrToValuePtr<FTimerHandle>(Actor);
    Tick(0.f);
    Tick(Period + .01f);
    if (!Timers.TimerExists(Handle) || Object("HudPanel")) return Fail(TEXT("waiting without controller"));
    auto* PC = World->SpawnActor<APlayerController>();
    if (!PC) return Fail(TEXT("spawn local player"));
    auto* Player = NewObject<ULocalPlayer>(GEngine);
    World->GetGameInstance()->AddLocalPlayer(Player, 0);
    PC->SetPlayer(Player);
    Tick(Period);

    // The SDK has no BP_HUD implementation. Supply only its return widget and visibility decision,
    // then execute the same mount, sample, paint and detach bytecode as in the game.
    UUserWidget* Main = nullptr;
    UCanvasPanel* Canvas = nullptr;
    UTextBlock* Sibling = nullptr;
    if (Mod.Native)
    {
        if (Object("HudPanel")) return Fail(TEXT("native must not fall back to overlay"));
        Main = UWidgetBlueprintLibrary::Create(World, Mod.MainClass, PC);
        Canvas = Main ? Cast<UCanvasPanel>(Main->GetWidgetFromName("AllCameraModes")) : nullptr;
        if (!Canvas || Canvas->GetChildrenCount()) return Fail(TEXT("native declaration must only contain an empty canvas"));
        Sibling = NewObject<UTextBlock>(Main);
        Sibling->SetVisibility(ESlateVisibility::Hidden);
        Canvas->AddChildToCanvas(Sibling);
        FindFieldChecked<FObjectPropertyBase>(Entry, "HudMain")->SetObjectPropertyValue_InContainer(Actor, Main);
        SetBool("HudEnabled", true);
        Invoke("HudMount");
    }
    auto* Panel = Cast<UUserWidget>(Object("HudPanel"));
    if (!Panel || Panel->GetOwningPlayer() != PC || Object("HudOwner") != PC) return Fail(TEXT("local owner"));
    Invoke("HudMount");
    if (Panel != Object("HudPanel")) return Fail(TEXT("single widget on refresh"));
    if (Canvas)
    {
        auto* Slot = Cast<UCanvasPanelSlot>(Panel->Slot);
        if (Panel->GetParent() != Canvas || Canvas->GetChildrenCount() != 2 || !Slot ||
            Slot->GetAnchors() != FAnchors(0, 0, 1, 1) || Slot->GetOffsets() != FMargin(0.f)) return Fail(TEXT("native mount or anchors"));
    }
    auto* Pawn = World->SpawnActor<APawn>();
    if (!Pawn) return Fail(TEXT("spawn pawn"));
    Pawn->CustomTimeDilation = 0.f;
    PC->SetPawn(Pawn);
    Invoke("HudMount");
    for (const auto& Line : Mod.Rows)
    {
        if (Line.Target != APawn::StaticClass() || Line.Member != "CustomTimeDilation") continue;
        auto* Value = Cast<UTextBlock>(Panel->GetWidgetFromName(Line.ValueBlock));
        if (Object(Line.Source) != Pawn || !Value || Value->GetText().ToString() != TEXT("0")) return Fail(TEXT("real zero sample"));
    }
    PC->SetPawn(nullptr);
    Invoke("HudMount");
    for (const auto& Line : Mod.Rows)
        if (Line.Target->IsChildOf(APawn::StaticClass()) && (Object(Line.Source) ||
            Panel->GetWidgetFromName(Line.Line)->GetVisibility() != ESlateVisibility::Collapsed)) return Fail(TEXT("lost pawn"));

    UUserWidget* Screen = Main ? Main : Panel;
    auto Slate = Screen->TakeWidget();
    auto* Card = Panel->GetWidgetFromName("HudCard");
    if (!Card) return Fail(TEXT("card missing"));
    auto Paint = [&](int32 Count)
    {
        for (int32 I = 0; I < Mod.Rows.Num(); ++I)
        {
            const Row& Line = Mod.Rows[I];
            SetBool(Line.Present, I < Count);
            FindFieldChecked<FTextProperty>(Entry, Line.Reading)->SetPropertyValue_InContainer(Actor,
                FText::AsCultureInvariant(FString::FromInt(I * 125)));
        }
        Invoke("HudPaint");
        Slate->SlatePrepass(1.f);
        if (Panel->GetVisibility() != (Count ? ESlateVisibility::HitTestInvisible : ESlateVisibility::Collapsed)) return false;
        for (int32 I = 0; I < Mod.Rows.Num(); ++I)
        {
            const Row& Line = Mod.Rows[I];
            auto* Box = Panel->GetWidgetFromName(Line.Line);
            auto* Value = Cast<UTextBlock>(Panel->GetWidgetFromName(Line.ValueBlock));
            if (!Box || !Value || Box->GetVisibility() != (I < Count ? ESlateVisibility::HitTestInvisible : ESlateVisibility::Collapsed) ||
                (I < Count && Value->GetText().ToString() != FString::FromInt(I * 125))) return false;
        }
        return true;
    };
    if (!Paint(0) || !Paint(Mod.Rows.Num())) return Fail(TEXT("absent and valid rows"));
    const float FullHeight = Card->GetDesiredSize().Y;
    if (FullHeight <= 0.f || !Paint(1) || (Mod.Rows.Num() > 1 && Card->GetDesiredSize().Y >= FullHeight))
        return Fail(TEXT("collapse missing rows and shrink the frame"));
    if (Mod.Native)
    {
        SetBool("HudEnabled", false);
        Invoke("HudPaint");
        if (Panel->GetVisibility() != ESlateVisibility::Collapsed) return Fail(TEXT("native visibility gate"));
        SetBool("HudEnabled", true);
    }
    if (!Paint(Mod.Rows.Num()) || !Preview(Mod, Screen)) return false;
    Actor->RouteEndPlay(EEndPlayReason::LevelTransition);
    if (Timers.TimerExists(Handle) || Object("HudOwner") || Object("HudPanel") || Panel->GetParent()) return Fail(TEXT("EndPlay release"));
    for (const auto& Line : Mod.Rows) if (Object(Line.Source)) return Fail(TEXT("source retained"));
    if (Canvas && (Object("HudMain") || Canvas->GetChildrenCount() != 1 || Canvas->GetChildAt(0) != Sibling ||
        Sibling->GetVisibility() != ESlateVisibility::Hidden)) return Fail(TEXT("native UI changed"));
    UE_LOG(LogTemp, Display, TEXT("HUD SDK only: %d rows, full height %g, native canvas fixture=%d"), Mod.Rows.Num(), FullHeight, Mod.Native);
    return true;
}

bool Verify(const Recipe& Mod)
{
    auto Asset = [](const FString& Path) { return Path + TEXT(".") + FPackageName::GetLongPackageAssetName(Path); };
    auto* Widget = LoadObject<UWidgetBlueprint>(nullptr, *Asset(Mod.PanelPath));
    auto* Class = Widget ? Cast<UWidgetBlueprintGeneratedClass>(Widget->GeneratedClass) : nullptr;
    if (!Class || Widget->Status == BS_Error || !CheckTree(Widget->WidgetTree, Mod) || !CheckTree(Class->GetWidgetTreeArchetype(), Mod))
        return Fail(TEXT("reloaded widget hierarchy"));
    auto* Defaults = Class->GetDefaultObject<UUserWidget>();
    if (Defaults->bIsFocusable || Defaults->GetVisibility() != ESlateVisibility::HitTestInvisible) return Fail(TEXT("input visibility"));
    auto* BP = LoadObject<UBlueprint>(nullptr, *Asset(Mod.EntryPath));
    if (!CheckGraph(BP, Class, Mod)) return Fail(TEXT("entry bytecode, references or recipe drift; regenerate from current recipe"));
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
    Instance->InitializeStandalone(TEXT("DRGHudCheck"));
    auto* World = Instance->GetWorld();
    World->InitializeActorsForPlay(FURL());
    const bool Passed = Exercise(World, BP->GeneratedClass, Mod);
    Instance->Shutdown();
    World->DestroyWorld(false);
    GEngine->DestroyWorldContext(World);
    World->MarkObjectsPendingKill();
    return Passed;
}
}
