#include "DRGLifecycleCommandlet.h"
#include "Watch/Watch.h"
#include "Blueprint/UserWidget.h"
#include "Engine/Engine.h"
#include "Engine/GameInstance.h"
#include "Engine/LocalPlayer.h"
#include "Engine/World.h"
#include "Framework/Application/SlateApplication.h"
#include "GameFramework/GameStateBase.h"
#include "GameFramework/PlayerController.h"
#include "Interfaces/ISlateNullRendererModule.h"
#include "TimerManager.h"
#include "UObject/StructOnScope.h"

namespace DRGLifecycle
{
static bool Fail(const TCHAR* Step)
{
    UE_LOG(LogTemp, Error, TEXT("QAWatch lifecycle failed: %s"), Step);
    return false;
}

static bool Exercise(UWorld* World, UClass* Entry)
{
    auto* Timer = FindFProperty<FStructProperty>(Entry, "WatchTimer");
    auto* Panel = FindFProperty<FObjectPropertyBase>(Entry, "WatchPanel");
    auto* Owner = FindFProperty<FObjectPropertyBase>(Entry, "WatchOwner");
    auto* Target = FindFProperty<FObjectPropertyBase>(Entry, "WatchTarget");
    auto* Next = FindFProperty<FObjectPropertyBase>(Entry, "WatchNext");
    auto* Count = FindFProperty<FIntProperty>(Entry, "WatchTotal");
    auto* Event = FindFProperty<FMulticastDelegateProperty>(AGameStateBase::StaticClass(), "OnActorBeginOverlap");
    if (!Timer || Timer->Struct != FTimerHandle::StaticStruct() || !Panel || !Owner || !Target || !Next || !Count ||
        !Event || Target->PropertyClass != AGameStateBase::StaticClass() || FindFProperty<FProperty>(Entry, "WatchRecord"))
        return Fail(TEXT("expected GameStateBase watch without capture"));

    auto& Timers = World->GetTimerManager();
    auto Tick = [&](float Delta)
    {
        ++GFrameCounter;
        Timers.Tick(Delta);
    };
    auto Handle = [&](AActor* Actor) { return *Timer->ContainerPtrToValuePtr<FTimerHandle>(Actor); };
    auto Begin = [&]()
    {
        AActor* Actor = World->SpawnActor<AActor>(Entry);
        if (Actor && !Actor->HasActorBegunPlay()) Actor->DispatchBeginPlay();
        Tick(0.f);
        return Actor;
    };
    auto Released = [&](AActor* Actor, FTimerHandle Previous)
    {
        return !Timers.TimerExists(Previous) && !Handle(Actor).IsValid() &&
            !Panel->GetObjectPropertyValue_InContainer(Actor) && !Owner->GetObjectPropertyValue_InContainer(Actor) &&
            !Target->GetObjectPropertyValue_InContainer(Actor) && !Next->GetObjectPropertyValue_InContainer(Actor);
    };

    // Abort while waiting, before the first refresh or any controller exists.
    AActor* Waiting = Begin();
    if (!Waiting || World->GetFirstPlayerController() || !Timers.TimerExists(Handle(Waiting)) ||
        Panel->GetObjectPropertyValue_InContainer(Waiting)) return Fail(TEXT("pending initialization"));
    const auto Early = Handle(Waiting);
    Waiting->RouteEndPlay(EEndPlayReason::LevelTransition);
    if (!Released(Waiting, Early)) return Fail(TEXT("transition before first sample"));

    auto* PC = World->SpawnActor<APlayerController>();
    auto* State = World->SpawnActor<AGameStateBase>();
    if (!PC || !State) return Fail(TEXT("spawn controller and state"));
    auto* Local = NewObject<ULocalPlayer>(GEngine);
    World->GetGameInstance()->AddLocalPlayer(Local, 0);
    PC->SetPlayer(Local);
    auto Signal = [&]() { return Event->GetMulticastDelegate(Event->ContainerPtrToValuePtr<void>(State)); };
    auto Broadcast = [&](AActor* Actor)
    {
        const auto* Listeners = Signal();
        if (!Listeners || Listeners->GetAllObjects().Num() != 1 || !Listeners->Contains(Actor, "WatchTriggered")) return false;
        FStructOnScope Arguments(Event->SignatureFunction);
        Listeners->ProcessMulticastDelegate<UObject>(Arguments.GetStructMemory());
        return Count->GetPropertyValue_InContainer(Actor) == 1;
    };

    // Deliberately keep the same signal source and prior actors alive. Destroying
    // the world between rounds would hide a stale registration or timer.
    AActor* Previous = nullptr;
    for (const auto Reason : {EEndPlayReason::LevelTransition, EEndPlayReason::RemovedFromWorld, EEndPlayReason::Destroyed})
    {
        AActor* Actor = Begin();
        if (!Actor || Count->GetPropertyValue_InContainer(Actor) != 0) return Fail(TEXT("clean re-entry"));
        const auto Active = Handle(Actor);
        Tick(DRGWatch::Period + .01f);
        auto* Widget = Cast<UUserWidget>(Panel->GetObjectPropertyValue_InContainer(Actor));
        if (!Timers.TimerExists(Active) || !Widget || Widget->GetOwningPlayer() != PC ||
            Target->GetObjectPropertyValue_InContainer(Actor) != State || !Broadcast(Actor))
            return Fail(TEXT("single listener on active panel"));
        if (Previous && Count->GetPropertyValue_InContainer(Previous) != 1) return Fail(TEXT("old listener fired"));
        if (Reason == EEndPlayReason::Destroyed)
        {
            if (!Actor->Destroy()) return Fail(TEXT("destroy actor"));
        }
        else Actor->RouteEndPlay(Reason);
        Tick(2.f * DRGWatch::Period);
        const auto* Listeners = Signal();
        if (!Released(Actor, Active) || !Released(Waiting, Early) || (Listeners && Listeners->GetAllObjects().Num()))
            return Fail(TEXT("timer, widget, owner, target or delegate retained"));
        Previous = Actor;
        UE_LOG(LogTemp, Display, TEXT("QAWatch release reason=%d, broadcasts=1, listeners=0"), int32(Reason));
    }
    return true;
}
}

int32 UDRGLifecycleCommandlet::Main(const FString& Params)
{
    auto* BP = LoadObject<UBlueprint>(nullptr, TEXT("/Game/QAWatch/InitCave.InitCave"));
    if (!GUsingNullRHI || !BP || BP->Status == BS_Error || !BP->GeneratedClass || BP->ParentClass != AActor::StaticClass())
    {
        UE_LOG(LogTemp, Error, TEXT("Expected -nullrhi and generated /Game/QAWatch/InitCave in isolated SDK"));
        return 1;
    }
    if (!FSlateApplication::IsInitialized())
    {
        FSlateApplication::Create();
        auto& Module = FModuleManager::Get().LoadModuleChecked<ISlateNullRendererModule>("SlateNullRenderer");
        FSlateApplication::Get().InitializeRenderer(Module.CreateSlateNullRenderer());
    }
    FEditorScriptExecutionGuard Guard;
    auto* Instance = NewObject<UGameInstance>(GEngine);
    Instance->InitializeStandalone(TEXT("QAWatchLifecycle"));
    auto* World = Instance->GetWorld();
    World->InitializeActorsForPlay(FURL());
    const bool Passed = DRGLifecycle::Exercise(World, BP->GeneratedClass);
    Instance->Shutdown();
    World->DestroyWorld(false);
    GEngine->DestroyWorldContext(World);
    World->MarkObjectsPendingKill();
    if (Passed) UE_LOG(LogTemp, Display, TEXT("DRG_LIFECYCLE_OK QAWatch simulated UE exits; no retail travel"));
    return Passed ? 0 : 1;
}
