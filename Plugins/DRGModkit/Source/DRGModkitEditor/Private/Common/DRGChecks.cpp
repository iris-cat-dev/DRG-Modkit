#include "DRGChecks.h"
#include "DRGGraph.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintGeneratedClass.h"
#include "Blueprint/WidgetBlueprintLibrary.h"
#include "Blueprint/WidgetTree.h"
#include "Components/Button.h"
#include "Components/TextBlock.h"
#include "Engine/Engine.h"
#include "Engine/GameInstance.h"
#include "Engine/GameViewportClient.h"
#include "Engine/LocalPlayer.h"
#include "Engine/UserInterfaceSettings.h"
#include "Engine/World.h"
#include "FindInBlueprintManager.h"
#include "Framework/Application/SlateApplication.h"
#include "GameFramework/PlayerController.h"
#include "ImageUtils.h"
#include "Interfaces/ISlateNullRendererModule.h"
#include "Interfaces/ISlateRHIRendererModule.h"
#include "Misc/App.h"
#include "Misc/PackageName.h"
#include "Misc/ScopeExit.h"
#include "RHI.h"
#include "RenderingThread.h"
#include "Slate/WidgetRenderer.h"
#include "UObject/Package.h"
#include "UObject/Script.h"
#include "UObject/StructOnScope.h"
#include "WidgetBlueprint.h"
#include "Widgets/SOverlay.h"

namespace DRGChecks
{
bool InWorld(TFunctionRef<bool(UWorld*)> Body)
{
    if (!FSlateApplication::IsInitialized()) FSlateApplication::Create();
    if (!FSlateApplication::Get().GetRenderer())
    {
        auto& Modules = FModuleManager::Get();
        auto Renderer = GUsingNullRHI || !FApp::CanEverRender()
            ? Modules.LoadModuleChecked<ISlateNullRendererModule>("SlateNullRenderer").CreateSlateNullRenderer()
            : Modules.LoadModuleChecked<ISlateRHIRendererModule>("SlateRHIRenderer").CreateSlateRHIRenderer();
        if (!FSlateApplication::Get().InitializeRenderer(Renderer, true))
        {
            UE_LOG(LogTemp, Error, TEXT("SDK check: could not initialize Slate renderer"));
            return false;
        }
    }

    FEditorScriptExecutionGuard Guard;
    auto* Instance = NewObject<UGameInstance>(GEngine);
    Instance->InitializeStandalone(TEXT("DRGChecks"));
    auto* World = Instance->GetWorld();
    // AddToViewport looks up this world's client, which only keeps a weak reference to the overlay.
    // No desktop window, scene viewport or change to GEngine->GameViewport is needed.
    auto Overlay = SNew(SOverlay);
    auto& Context = *Instance->GetWorldContext();
    auto* Viewport = NewObject<UGameViewportClient>(GEngine);
    Context.GameViewport = Viewport;
    Viewport->Init(Context, Instance, false);
    Viewport->SetViewportOverlayWidget(nullptr, Overlay);
    ON_SCOPE_EXIT
    {
        Viewport->RemoveAllViewportWidgets();
        Instance->Shutdown();
        World->DestroyWorld(false);
        GEngine->DestroyWorldContext(World);
        World->MarkObjectsPendingKill();
    };
    World->InitializeActorsForPlay(FURL());
    return Body(World);
}

APlayerController* AddLocalPlayer(UWorld* World)
{
    auto* Instance = IsValid(World) ? World->GetGameInstance() : nullptr;
    if (!Instance) return nullptr;
    auto* PC = World->SpawnActor<APlayerController>();
    if (!PC) return nullptr;
    auto* Player = NewObject<ULocalPlayer>(GEngine);
    if (Instance->AddLocalPlayer(Player, Instance->GetNumLocalPlayers()) == INDEX_NONE)
    {
        PC->Destroy(true);
        return nullptr;
    }
    PC->SetPlayer(Player);
    return PC;
}

bool Signal(UObject* Source, FName Delegate, TFunction<void(UFunction*, void*)> Fill)
{
    auto* Prop = IsValid(Source) ? FindFProperty<FMulticastDelegateProperty>(Source->GetClass(), Delegate) : nullptr;
    if (!Prop || !Prop->SignatureFunction) return false;
    auto* Event = Prop->GetMulticastDelegate(Prop->ContainerPtrToValuePtr<void>(Source));
    // IsBound alone also counts expired weak targets.
    if (!Event || !Event->GetAllObjects().Num()) return false;
    if (!Fill && !Prop->SignatureFunction->ParmsSize)
    {
        Event->ProcessMulticastDelegate<UObject>(nullptr);
        return true;
    }
    FStructOnScope Params(Prop->SignatureFunction);
    if (Fill) Fill(Prop->SignatureFunction, Params.GetStructMemory());
    Event->ProcessMulticastDelegate<UObject>(Params.GetStructMemory());
    return true;
}

UUserWidget* Window(APlayerController* PC, const FString& PackagePath)
{
    if (!IsValid(PC) || !PC->IsLocalPlayerController()) return nullptr;
    UClass* Parent = DRGModkit::FSD(TEXT("WindowWidget"));
    const FName Name(*FPackageName::GetLongPackageAssetName(PackagePath));
    auto* Package = FindPackage(nullptr, *PackagePath);
    // Only reuse our in-memory declaration; never load or overwrite a real asset for a check.
    auto* Host = Package && Package->HasAnyFlags(RF_Transient) ? FindObjectFast<UWidgetBlueprint>(Package, Name) : nullptr;
    if (!Host || !Host->HasAnyFlags(RF_Transient) || Host->ParentClass != Parent)
    {
        if (!DRGModkit::CanCreatePackage(PackagePath)) return nullptr;
        FFindInBlueprintSearchManager::Get();
        Package = CreatePackage(*PackagePath);
        Package->SetFlags(RF_Transient);
        ON_SCOPE_EXIT { Package->SetDirtyFlag(false); };
        Host = Cast<UWidgetBlueprint>(FKismetEditorUtilities::CreateBlueprint(Parent, Package, Name, BPTYPE_Normal,
            UWidgetBlueprint::StaticClass(), UWidgetBlueprintGeneratedClass::StaticClass()));
        if (!Host) return nullptr;
        Host->ClearFlags(RF_Standalone);
        Host->SetFlags(RF_Transient);
        if (!Host->WidgetTree) return nullptr;
        Host->WidgetTree->RootWidget = Host->WidgetTree->ConstructWidget<UTextBlock>();
        if (!DRGModkit::CompileBlueprint(Host)) return nullptr;
        Host->GeneratedClass->SetFlags(RF_Transient);
    }
    if (Host->Status == BS_Error || !Host->GeneratedClass) return nullptr;
    return UWidgetBlueprintLibrary::Create(PC, Host->GeneratedClass.Get(), PC);
}

TSharedRef<SWidget> Prepass(UUserWidget* Panel)
{
    auto Slate = Panel->TakeWidget();
    Slate->SlatePrepass(1.f);
    return Slate;
}

bool Click(UUserWidget* Panel, FName ButtonName)
{
    auto* Button = IsValid(Panel) ? Cast<UButton>(Panel->GetWidgetFromName(ButtonName)) : nullptr;
    return IsValid(Button) && Button->IsVisible() && Button->GetIsEnabled() && Signal(Button, "OnClicked");
}

bool Render(UUserWidget* Panel, FIntPoint Size, const FString& AbsolutePngPath)
{
    if (GUsingNullRHI || !FApp::CanEverRender())
    {
        UE_LOG(LogTemp, Error, TEXT("SDK preview requires -AllowCommandletRendering without -nullrhi"));
        return false;
    }
    const int32 Limit = GetMax2DTextureDimension();
    if (!IsValid(Panel) || Size.X <= 0 || Size.Y <= 0 || Size.X > Limit || Size.Y > Limit ||
        !IFileManager::Get().MakeDirectory(*FPaths::GetPath(AbsolutePngPath), true))
    {
        UE_LOG(LogTemp, Error, TEXT("Invalid SDK preview widget, dimensions or directory: %dx%d %s"), Size.X, Size.Y, *AbsolutePngPath);
        return false;
    }
    const float DPI = GetDefault<UUserInterfaceSettings>()->GetDPIScaleBasedOnSize(Size);
    const FVector2D DrawSize(Size);
    auto Slate = Panel->TakeWidget();
    FWidgetRenderer Renderer(false);
    // DrawWidget queues work that references Renderer, including on paths where no pixels are read back.
    ON_SCOPE_EXIT { FlushRenderingCommands(); };
    auto* Target = FWidgetRenderer::CreateTargetFor(DrawSize, TF_Bilinear, Renderer.GetUseGammaCorrection());
    if (!Target) return false;
    // DrawWidget does its own scaled prepass and restores the original Slate parent after drawing.
    Renderer.DrawWidget(Target, Slate, DPI, DrawSize, 0.f, false);
    TUniquePtr<FArchive> File(IFileManager::Get().CreateFileWriter(*AbsolutePngPath));
    if (!File || !FImageUtils::ExportRenderTarget2DAsPNG(Target, *File) || !File->Close())
    {
        UE_LOG(LogTemp, Error, TEXT("Cannot write SDK preview PNG: %s"), *AbsolutePngPath);
        return false;
    }
    UE_LOG(LogTemp, Display, TEXT("SDK widget preview, %dx%d DPI=%g: %s"), Size.X, Size.Y, DPI, *AbsolutePngPath);
    return true;
}
}
