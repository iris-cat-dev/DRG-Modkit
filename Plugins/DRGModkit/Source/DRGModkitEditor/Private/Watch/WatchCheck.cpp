#include "Watch.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintGeneratedClass.h"
#include "Blueprint/WidgetTree.h"
#include "Components/SceneComponent.h"
#include "Components/TextBlock.h"
#include "Engine/Engine.h"
#include "Engine/GameInstance.h"
#include "Engine/LocalPlayer.h"
#include "Engine/World.h"
#include "Framework/Application/SlateApplication.h"
#include "GameFramework/GameStateBase.h"
#include "GameFramework/Pawn.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/SaveGame.h"
#include "ImageUtils.h"
#include "Interfaces/ISlateNullRendererModule.h"
#include "Interfaces/ISlateRHIRendererModule.h"
#include "K2Node_AddDelegate.h"
#include "K2Node_RemoveDelegate.h"
#include "Misc/App.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Slate/WidgetRenderer.h"
#include "TimerManager.h"
#include "UObject/StructOnScope.h"
#include "WidgetBlueprint.h"

namespace DRGWatch
{
using namespace DRGModkit;

static bool Fail(const TCHAR* Reason)
{
    UE_LOG(LogTemp, Error, TEXT("Watch check failed: %s"), Reason);
    return false;
}

static bool CheckPanel(UWidgetTree* Tree, const Recipe& Mod)
{
    if (!Tree || !Tree->RootWidget || Tree->RootWidget->GetVisibility() != ESlateVisibility::HitTestInvisible) return false;
    auto* Title = Tree->FindWidget<UTextBlock>("WatchTitle");
    auto* Signal = Tree->FindWidget<UTextBlock>("WatchSignal");
    auto* Count = Tree->FindWidget<UTextBlock>("WatchCount");
    if (!Title || Title->GetText().ToString() != Mod.Title() || !Tree->FindWidget<UTextBlock>("WatchRole") ||
        !Tree->FindWidget<UTextBlock>("WatchValue")) return false;
    return Mod.Event ? Signal && Signal->GetText().ToString() == Mod.Event->GetName() && Count : !Signal && !Count;
}

static bool CheckEntry(UBlueprint* BP, UClass* Panel, const Recipe& Mod)
{
    if (!BP || BP->Status == BS_Error || !BP->GeneratedClass || BP->ParentClass != AActor::StaticClass()) return false;
    UClass* Class = BP->GeneratedClass;
    auto* Target = FindFProperty<FObjectPropertyBase>(Class, "WatchTarget");
    auto* Widget = FindFProperty<FObjectPropertyBase>(Class, "WatchPanel");
    auto* Graph = FBlueprintEditorUtils::FindEventGraph(BP);
    if (!Graph || !Target || Target->PropertyClass != Mod.Target || !Widget || Widget->PropertyClass != Panel) return false;
    auto Compiled = [Class](FName Name)
    {
        auto* Fn = Class->FindFunctionByName(Name);
        return Fn && Fn->Script.Num() > 0;
    };
    if (!Compiled("ReceiveBeginPlay") || !Compiled("ReceiveEndPlay") || !Compiled("WatchRefresh") ||
        Compiled("WatchTriggered") != (Mod.Event != nullptr)) return false;
    auto* Record = FindFProperty<FObjectPropertyBase>(Class, "WatchRecord");
    if (Compiled("WatchFlush") != Mod.Capture() || (Record != nullptr) != Mod.Capture()) return false;
    if (Record)
    {
        auto* Data = LoadObject<UBlueprint>(nullptr, *(Mod.RecordPath + TEXT(".SG_WatchEvents")));
        if (!Data || Data->Status == BS_Error || Data->ParentClass != USaveGame::StaticClass() ||
            Data->GeneratedClass != Record->PropertyClass) return false;
    }
    bool Read = false, Bind = false, Remove = false;
    for (auto* Node : Graph->Nodes)
    {
        if (auto* Call = Cast<UK2Node_CallFunction>(Node))
            Read |= Mod.Getter && Call->GetFunctionName() == Mod.Member;
        if (auto* Field = Cast<UK2Node_VariableGet>(Node))
            Read |= !Mod.Getter && Field->VariableReference.GetMemberName() == Mod.Member;
        if (auto* Add = Cast<UK2Node_AddDelegate>(Node)) Bind |= Mod.Event && Add->GetPropertyName() == Mod.Event->GetFName();
        if (auto* Drop = Cast<UK2Node_RemoveDelegate>(Node)) Remove |= Mod.Event && Drop->GetPropertyName() == Mod.Event->GetFName();
    }
    return Read && (!Mod.Event || (Bind && Remove));
}

static bool Preview(UUserWidget* Panel, const Recipe& Mod)
{
    if (!FParse::Param(FCommandLine::Get(), TEXT("Preview"))) return true;
    if (GUsingNullRHI || !FApp::CanEverRender()) return Fail(TEXT("preview requires -AllowCommandletRendering without -nullrhi"));
    const FString Folder = FPaths::ProjectSavedDir() / TEXT("Modkit") / Mod.Id;
    if (!IFileManager::Get().MakeDirectory(*Folder, true)) return Fail(TEXT("preview directory"));
    FWidgetRenderer Renderer(false);
    auto* Texture = Renderer.DrawWidget(Panel->TakeWidget(), FVector2D(1600, 900));
    const FString Path = Folder / TEXT("WatchPreview.png");
    TUniquePtr<FArchive> Output(IFileManager::Get().CreateFileWriter(*Path));
    if (!Texture || !Output || !FImageUtils::ExportRenderTarget2DAsPNG(Texture, *Output) || !Output->Close())
        return Fail(TEXT("watch preview PNG"));
    UE_LOG(LogTemp, Display, TEXT("Watch preview: %s"), *Path);
    return true;
}

// Supply non-default values only to our isolated listener. No gameplay
// function is invoked to synthesize damage, overlaps, etc.
static void FillArguments(const Recipe& Mod, void* Data, UObject* Source, int32 Seq)
{
    for (const auto& Arg : Mod.Arguments)
    {
        if (Arg.Category.IsNone()) continue;
        FProperty* P = Arg.Property;
        if (auto* Float = CastField<FFloatProperty>(P)) Float->SetPropertyValue_InContainer(Data, 10.25f + Seq);
        else if (auto* Int = CastField<FIntProperty>(P)) Int->SetPropertyValue_InContainer(Data, 10 + Seq);
        else if (auto* Wide = CastField<FInt64Property>(P)) Wide->SetPropertyValue_InContainer(Data, 5000000000LL + Seq);
        else if (auto* Flag = CastField<FBoolProperty>(P)) Flag->SetPropertyValue_InContainer(Data, Seq % 2 != 0);
        else if (auto* Name = CastField<FNameProperty>(P)) Name->SetPropertyValue_InContainer(Data, FName("TestBone"));
        else if (auto* Byte = CastField<FByteProperty>(P))
        {
            if (!Byte->Enum) Byte->SetPropertyValue_InContainer(Data, uint8(10 + Seq));
        }
        else if (auto* Object = CastField<FObjectProperty>(P))
        {
            if (Source->IsA(Object->PropertyClass)) Object->SetObjectPropertyValue_InContainer(Data, Source);
        }
    }
}

static bool CheckSample(const Recipe& Mod, UObject* Record, UObject* Source, void* Data, int32 Seq)
{
    auto Matches = [&](FName Name, FName Type, const void* Expected)
    {
        auto* Field = FindFProperty<FArrayProperty>(Record->GetClass(), Mod.Key(Name));
        if (!Field || Field->Inner->GetID() != Type) return false;
        FScriptArrayHelper Column(Field, Field->ContainerPtrToValuePtr<void>(Record));
        return Column.Num() == FMath::Min(Seq, Capacity) &&
            (!Expected || Field->Inner->Identical(Column.GetRawPtr((Seq - 1) % Capacity), Expected));
    };
    const float Time = Source->GetWorld()->TimeSeconds;
    const FString Target = Source->GetName();
    if (!Matches("WatchTimes", "FloatProperty", &Time) || !Matches("WatchTargets", "StrProperty", &Target)) return false;
    // Check the exact fixture value between refreshes, not the previous HUD text.
    const void* Sample = nullptr;
    float Interval = 0;
    if (Mod.Member == "CustomTimeDilation" && Source->IsA<APawn>()) Sample = &CastChecked<APawn>(Source)->CustomTimeDilation;
    else if (Mod.Member == "GetServerWorldTimeSeconds" && Source->IsA<AGameStateBase>()) Sample = &Time;
    else if (Mod.Member == "GetComponentTickInterval" && Source->IsA<USceneComponent>())
    {
        Interval = CastChecked<USceneComponent>(Source)->GetComponentTickInterval();
        Sample = &Interval;
    }
    if (!Matches("WatchValues", Mod.Scalar->GetID(), Sample)) return false;
    for (const auto& Arg : Mod.Arguments)
    {
        if (Arg.Category.IsNone()) continue;
        FProperty* P = Arg.Property;
        if (Arg.Category == K2::PC_String)
        {
            auto* Object = CastField<FObjectProperty>(P);
            const FString Text = Object ? GetNameSafe(Object->GetObjectPropertyValue_InContainer(Data)) :
                CastFieldChecked<FNameProperty>(P)->GetPropertyValue_InContainer(Data).ToString();
            if (!Matches(Arg.Column, "StrProperty", &Text)) return false;
        }
        else if (Arg.Category == K2::PC_Int && !P->IsA<FIntProperty>())
        {
            const int32 Enum = *P->ContainerPtrToValuePtr<uint8>(Data);
            if (!Matches(Arg.Column, "IntProperty", &Enum)) return false;
        }
        else if (!Matches(Arg.Column, P->GetID(), P->ContainerPtrToValuePtr<void>(Data))) return false;
    }
    return true;
}

static bool ExportCapture(const Recipe& Mod, const FString& Slot, UObject* Record, int32 Total)
{
    if (Total == 0 && Mod.Prefix.IsEmpty())
    {
        UE_LOG(LogTemp, Display, TEXT("Watch SDK: no target broadcast; event capture not exercised, no file exported"));
        return !Game::DoesSaveGameExist(Slot, 0);
    }
    TArray<uint8> Bytes;
    if (!Game::LoadDataFromSlot(Bytes, Slot, 0)) return false;
    auto* Saved = Game::LoadGameFromMemory(Bytes);
    if (!Saved || Saved->GetClass() != Record->GetClass()) return false;
    for (TFieldIterator<FProperty> It(Saved->GetClass(), EFieldIteratorFlags::ExcludeSuper); It; ++It)
        if (!It->Identical_InContainer(Saved, Record)) return false;
    auto* Count = FindFProperty<FIntProperty>(Saved->GetClass(), "WatchTotal");
    if (!Count || Count->GetPropertyValue_InContainer(Saved) != Total) return false;
    const FString Folder = FPaths::ProjectSavedDir() / TEXT("Modkit") / Mod.Id;
    const FString Output = Folder / (Mod.Prefix.IsEmpty() ? TEXT("WatchEvents.sav") : TEXT("Trace.sav"));
    if (!IFileManager::Get().MakeDirectory(*Folder, true) || !FFileHelper::SaveArrayToFile(Bytes, *Output)) return false;
    UE_LOG(LogTemp, Display, TEXT("%s broadcasts=%d %s"), Mod.Prefix.IsEmpty() ? TEXT("DRG_WATCH_CAPTURE_OK") :
        TEXT("DRG_TRACE_CAPTURE_OK"), Total, *Output);
    return true;
}

static bool Exercise(UWorld* World, UClass* Entry, const Recipe& Mod, const FString& Slot)
{
    auto* Actor = World->SpawnActor<AActor>(Entry);
    if (!Actor || World->GetFirstPlayerController()) return Fail(TEXT("isolated world without controller"));
    if (Mod.Capture())
    {
        auto* Field = FindFProperty<FStrProperty>(Entry, "WatchSlot");
        if (!Field || Field->GetPropertyValue_InContainer(Actor) != Mod.Slot()) return Fail(TEXT("capture slot"));
        Field->SetPropertyValue_InContainer(Actor, Slot);
    }
    if (!Actor->HasActorBegunPlay()) Actor->DispatchBeginPlay();
    auto Object = [&](FName Name) { return FindFieldChecked<FObjectPropertyBase>(Entry, Name)->GetObjectPropertyValue_InContainer(Actor); };
    auto& Timers = World->GetTimerManager();
    const auto Handle = *FindFieldChecked<FStructProperty>(Entry, "WatchTimer")->ContainerPtrToValuePtr<FTimerHandle>(Actor);
    UObject* Record = Mod.Capture() ? Object("WatchRecord") : nullptr;
    FTimerHandle SaveHandle;
    if (Mod.Capture())
    {
        SaveHandle = *FindFieldChecked<FStructProperty>(Entry, "WatchSaveTimer")->ContainerPtrToValuePtr<FTimerHandle>(Actor);
        if (!Record || !Timers.TimerExists(SaveHandle)) return Fail(TEXT("capture setup"));
        auto Text = [&](FName Name)
        {
            auto* Field = FindFProperty<FStrProperty>(Record->GetClass(), Name);
            return Field ? Field->GetPropertyValue_InContainer(Record) : FString();
        };
        if (Text("WatchSide") != TEXT("Standalone") || Text("WatchClass") != Mod.Target->GetPathName() ||
            Text("WatchEvent") != Mod.Event->GetName() || Text("WatchMember") != Mod.Member.ToString() ||
            Text("WatchSignature") != Mod.Signature) return Fail(TEXT("capture metadata"));
    }
    auto Tick = [&]() { ++GFrameCounter; Timers.Tick(Period); };
    ++GFrameCounter;
    Timers.Tick(0.f);
    ++GFrameCounter;
    Timers.Tick(Period + .01f);
    if (!Timers.TimerExists(Handle) || Object("WatchPanel") || Object("WatchTarget")) return Fail(TEXT("late player wait"));
    auto* PC = World->SpawnActor<APlayerController>();
    if (!PC) return Fail(TEXT("spawn player"));
    auto* Local = NewObject<ULocalPlayer>(GEngine);
    World->GetGameInstance()->AddLocalPlayer(Local, 0);
    PC->SetPlayer(Local);

    // Only construct known engine fixtures. An arbitrary retail class need not be spawnable in the SDK.
    const bool State = Mod.Target == AGameStateBase::StaticClass();
    const bool Component = Mod.Target == USceneComponent::StaticClass() || Mod.Target == UActorComponent::StaticClass();
    const bool Pawn = Mod.Target == APawn::StaticClass() || Component;
    auto ClearState = [World]()
    {
        // TimerManager restores GameState from its level collection before running each delegate.
        World->SetGameState(nullptr);
        if (auto* Collection = World->FindCollectionByType(ELevelCollectionType::DynamicSourceLevels))
            Collection->SetGameState(nullptr);
    };
    if (State) ClearState();
    if (Pawn) PC->SetPawn(nullptr);
    Tick();
    auto* Panel = Cast<UUserWidget>(Object("WatchPanel"));
    if (!Panel || Panel->GetOwningPlayer() != PC || Object("WatchOwner") != PC) return Fail(TEXT("HUD creation"));
    auto Caption = [Panel](FName Name)
    {
        auto* Block = Cast<UTextBlock>(Panel->GetWidgetFromName(Name));
        return Block ? Block->GetText().ToString() : FString();
    };
    if (Caption("WatchRole") != TEXT("Local server")) return Fail(TEXT("standalone role"));
    auto Missing = [&]() { return !Object("WatchTarget") && Caption("WatchValue") == TEXT("Not found"); };
    if ((State || Pawn) && !Missing()) return Fail(TEXT("absent target"));

    auto NewTarget = [&]() -> UObject*
    {
        if (State) return World->SpawnActor<AGameStateBase>();
        APawn* NewPawn = World->SpawnActor<APawn>();
        if (!NewPawn) return nullptr;
        PC->SetPawn(NewPawn);
        if (!Component) return NewPawn;
        auto* Scene = NewObject<USceneComponent>(NewPawn);
        NewPawn->SetRootComponent(Scene);
        Scene->RegisterComponent();
        return Scene;
    };
    UObject* Source = (State || Pawn) ? NewTarget() : Object("WatchTarget");
    if ((State || Pawn) && !Source) return Fail(TEXT("spawn watch target"));
    auto Sample = [&](float Input)
    {
        if (State) World->TimeSeconds = Input;
        if (Pawn && !Component) CastChecked<APawn>(Source)->CustomTimeDilation = Input;
        if (Component) CastChecked<USceneComponent>(Source)->SetComponentTickInterval(Input);
        Tick();
        if (Object("WatchPanel") != Panel || Object("WatchTarget") != Source) return false;
        if (!Source) return Missing();
        const FString Value = Caption("WatchValue");
        if (Value.IsEmpty() || Value == TEXT("--") || Value == TEXT("Not found")) return false;
        if ((State && Mod.Member == "GetServerWorldTimeSeconds") || (Pawn && !Component && Mod.Member == "CustomTimeDilation") ||
            (Component && Mod.Member == "GetComponentTickInterval")) return Value == FString::SanitizeFloat(Input);
        return true;
    };
    if (!Sample(2.25f) || !Sample(3.5f)) return Fail(TEXT("consecutive readings on a single panel"));

    auto Signal = [&](UObject* Target) -> const FMulticastScriptDelegate*
    {
        return Mod.Event && Target ? Mod.Event->GetMulticastDelegate(Mod.Event->ContainerPtrToValuePtr<void>(Target)) : nullptr;
    };
    auto Bound = [&](UObject* Target)
    {
        auto* Delegate = Signal(Target);
        return Delegate && Delegate->Contains(Actor, "WatchTriggered");
    };
    int32 Total = 0;
    auto Trigger = [&]()
    {
        if (!Mod.Event || !Source) return true;
        if (!Bound(Source) || Caption("WatchCount") != FString::FromInt(Total)) return false;
        // Do not deliver synthetic arguments to any unrelated game listener.
        auto* Delegate = Signal(Source);
        if (Delegate->GetAllObjects().Num() != 1) return false;
        FStructOnScope Args(Mod.Event->SignatureFunction);
        if (Record)
        {
            FillArguments(Mod, Args.GetStructMemory(), Source, Total + 1);
            World->TimeSeconds = float(Total + 1);
            if (Pawn && !Component) CastChecked<APawn>(Source)->CustomTimeDilation += .125f;
        }
        Delegate->ProcessMulticastDelegate<UObject>(Args.GetStructMemory());
        ++Total;
        if (Record && !CheckSample(Mod, Record, Source, Args.GetStructMemory(), Total)) return false;
        Tick();
        return Caption("WatchCount") == FString::FromInt(Total);
    };
    if (!Trigger()) return Fail(TEXT("single delegate subscription and count"));
    if (Record && Total)
    {
        if (Game::DoesSaveGameExist(Slot, 0)) return Fail(TEXT("unexpected per-event write"));
        if (State || Pawn)
        {
            ++GFrameCounter;
            Timers.Tick(Timers.GetTimerRemaining(SaveHandle) + .01f);
            if (!Game::DoesSaveGameExist(Slot, 0)) return Fail(TEXT("capture periodic flush"));
        }
    }
    if (State || Pawn)
    {
        UObject* Before = Source;
        if (State) ClearState();
        else PC->SetPawn(nullptr);
        Tick();
        if (!Missing() || Bound(Before)) return Fail(TEXT("target loss or stale subscription"));
        Source = NewTarget();
        if (!Source || !Sample(4.75f) || !Trigger()) return Fail(TEXT("replacement target"));
        if (Pawn)
        {
            Before = Source;
            Source = NewTarget();
            if (!Source || !Sample(6.25f) || Bound(Before) || !Trigger()) return Fail(TEXT("live pawn switch"));
        }
    }
    if (!Preview(Panel, Mod)) return false;
    UE_LOG(LogTemp, Display, TEXT("Watch SDK: %s = %s; target=%s; broadcasts=%d"), *Mod.Title(), *Caption("WatchValue"), *GetNameSafe(Source), Total);
    if (Record && Total > 0 && FindFieldChecked<FIntProperty>(Entry, "WatchWritten")->GetPropertyValue_InContainer(Actor) == Total)
        return Fail(TEXT("expected a pending final sample before EndPlay"));
    Actor->RouteEndPlay(EEndPlayReason::LevelTransition);
    if (Timers.TimerExists(Handle) || Object("WatchPanel") || Object("WatchOwner") || Object("WatchTarget") || Bound(Source) ||
        (Mod.Event && Object("WatchNext"))) return Fail(TEXT("EndPlay release"));
    if (Record && (Timers.TimerExists(SaveHandle) || Object("WatchRecord") || !ExportCapture(Mod, Slot, Record, Total)))
        return Fail(TEXT("capture release, final flush or save round trip"));
    return true;
}

static bool ExerciseTrace(UWorld* World, UClass* Entry, const TArray<Recipe>& Sources, const FString& Slot)
{
    const auto& First = Sources[0];
    auto* Actor = World->SpawnActor<AActor>(Entry);
    auto* SlotField = FindFProperty<FStrProperty>(Entry, "WatchSlot");
    auto* Origin = FindFProperty<FStrProperty>(Entry, "TraceOrigin");
    if (!Actor || Actor->HasActorBegunPlay() || !SlotField || !Origin ||
        SlotField->GetPropertyValue_InContainer(Actor) != First.Slot() ||
        Origin->GetPropertyValue_InContainer(Actor) != TEXT("Game")) return Fail(TEXT("trace SDK slot isolation"));
    SlotField->SetPropertyValue_InContainer(Actor, Slot);
    Origin->SetPropertyValue_InContainer(Actor, TEXT("SDK"));
    Actor->DispatchBeginPlay();
    auto Object = [&](FName Name)
    {
        auto* Field = FindFProperty<FObjectPropertyBase>(Entry, Name);
        return Field ? Field->GetObjectPropertyValue_InContainer(Actor) : nullptr;
    };
    auto* Record = Object("WatchRecord");
    if (!Record || !Game::DoesSaveGameExist(Slot, 0)) return Fail(TEXT("trace initial empty slot"));
    auto Text = [&](FName Name)
    {
        auto* Field = FindFProperty<FStrProperty>(Record->GetClass(), Name);
        return Field ? Field->GetPropertyValue_InContainer(Record) : FString();
    };
    FGuid Session;
    if (!FGuid::ParseExact(Text("TraceSession"), EGuidFormats::Digits, Session) || !Session.IsValid() ||
        Text("TraceOrigin") != TEXT("SDK") || Text("WatchSide") != TEXT("Standalone") ||
        Text("TraceEntry") != FPackageName::GetLongPackageAssetName(First.EntryPath)) return Fail(TEXT("trace identity"));
    for (const Recipe& Mod : Sources)
    {
        if (Text(Mod.Key("WatchName")) != Mod.Alias || Text(Mod.Key("WatchClass")) != Mod.Target->GetPathName() ||
            Text(Mod.Key("WatchMember")) != Mod.Member.ToString() || Text(Mod.Key("WatchEvent")) != Mod.Event->GetName() ||
            Text(Mod.Key("WatchSignature")) != Mod.Signature) return Fail(TEXT("trace source metadata"));
    }

    auto& Timers = World->GetTimerManager();
    auto Handle = [&](FName Name)
    {
        auto* Field = FindFProperty<FStructProperty>(Entry, Name);
        return Field ? *Field->ContainerPtrToValuePtr<FTimerHandle>(Actor) : FTimerHandle();
    };
    const auto RefreshTimer = Handle("WatchTimer"), SaveTimer = Handle("WatchSaveTimer");
    if (!Timers.TimerExists(RefreshTimer) || !Timers.TimerExists(SaveTimer)) return Fail(TEXT("trace timers"));
    auto Tick = [&](float Seconds) { ++GFrameCounter; Timers.Tick(Seconds); };
    Tick(0.f);
    auto* PC = World->SpawnActor<APlayerController>();
    if (!PC) return Fail(TEXT("trace local player"));
    auto* Local = NewObject<ULocalPlayer>(GEngine);
    World->GetGameInstance()->AddLocalPlayer(Local, 0);
    PC->SetPlayer(Local);
    auto* State = World->SpawnActor<AGameStateBase>();
    if (!State) return Fail(TEXT("trace game state"));
    auto Signal = [](const Recipe& Mod, UObject* Target) -> const FMulticastScriptDelegate*
    {
        return Target ? Mod.Event->GetMulticastDelegate(Mod.Event->ContainerPtrToValuePtr<void>(Target)) : nullptr;
    };
    auto Bound = [&](const Recipe& Mod, UObject* Target)
    {
        const auto* Delegate = Signal(Mod, Target);
        return Delegate && Delegate->Contains(Actor, Mod.Key("WatchTriggered"));
    };
    TArray<UObject*> Previous;
    Previous.SetNumZeroed(Sources.Num());
    int32 Global = 0;
    for (int32 Round = 1; Round <= 2; ++Round)
    {
        auto* Pawn = World->SpawnActor<APawn>();
        if (!Pawn) return Fail(TEXT("trace pawn"));
        PC->SetPawn(Pawn);
        auto* Scene = NewObject<USceneComponent>(Pawn);
        Pawn->SetRootComponent(Scene);
        Scene->RegisterComponent();
        Tick(Period + .01f);
        Tick(Period);
        for (int32 Index = 0; Index < Sources.Num(); ++Index)
        {
            const Recipe& Mod = Sources[Index];
            UObject* Target = Object(Mod.Key("WatchTarget"));
            if ((Mod.Target == APawn::StaticClass() && Target != Pawn) ||
                (Mod.Target == AGameStateBase::StaticClass() && Target != State) ||
                (Mod.Target == APlayerController::StaticClass() && Target != PC) ||
                ((Mod.Target == USceneComponent::StaticClass() || Mod.Target == UActorComponent::StaticClass()) && Target != Scene) ||
                (Previous[Index] != Target && Bound(Mod, Previous[Index]))) return Fail(TEXT("trace target switch"));
            Previous[Index] = Target;
            if (!Target)
            {
                UE_LOG(LogTemp, Display, TEXT("Trace SDK: %s target unavailable, no broadcast"), *Mod.Alias);
                continue;
            }
            const auto* Delegate = Signal(Mod, Target);
            if (!Bound(Mod, Target) || Delegate->GetAllObjects().Num() != 1) return Fail(TEXT("trace isolated binding"));
            World->TimeSeconds = float(++Global) * .25f;
            Pawn->CustomTimeDilation = float(Round) + .125f;
            Scene->SetComponentTickInterval(float(Round) + .5f);
            FStructOnScope Args(Mod.Event->SignatureFunction);
            FillArguments(Mod, Args.GetStructMemory(), Target, Global);
            Delegate->ProcessMulticastDelegate<UObject>(Args.GetStructMemory());
            if (!CheckSample(Mod, Record, Target, Args.GetStructMemory(), Round)) return Fail(TEXT("trace callback sample"));
            auto* Seq = FindFProperty<FArrayProperty>(Record->GetClass(), Mod.Key("WatchSeq"));
            if (!Seq || !Seq->Inner->IsA<FIntProperty>()) return Fail(TEXT("trace ordinal column"));
            FScriptArrayHelper Values(Seq, Seq->ContainerPtrToValuePtr<void>(Record));
            if (Values.Num() != Round || *reinterpret_cast<int32*>(Values.GetRawPtr(Round - 1)) != Global)
                return Fail(TEXT("trace callback order"));
        }
        if (Round == 1)
        {
            Tick(Timers.GetTimerRemaining(SaveTimer) + .01f);
            auto* Disk = Game::LoadGameFromSlot(Slot, 0);
            auto* Total = Disk ? FindFProperty<FIntProperty>(Disk->GetClass(), "WatchTotal") : nullptr;
            if (!Total || Total->GetPropertyValue_InContainer(Disk) != Global) return Fail(TEXT("trace periodic flush"));
        }
    }
    Actor->RouteEndPlay(EEndPlayReason::LevelTransition);
    for (int32 Index = 0; Index < Sources.Num(); ++Index)
    {
        const auto& Mod = Sources[Index];
        if (Object(Mod.Key("WatchTarget")) || Object(Mod.Key("WatchNext")) || Bound(Mod, Previous[Index]))
            return Fail(TEXT("trace delegate release"));
    }
    if (Timers.TimerExists(RefreshTimer) || Timers.TimerExists(SaveTimer) || Object("WatchRecord") ||
        !ExportCapture(First, Slot, Record, Global)) return Fail(TEXT("trace cleanup and final flush"));
    return true;
}

bool VerifyTrace(const TArray<Recipe>& Sources)
{
    const auto& First = Sources[0];
    auto* BP = LoadObject<UBlueprint>(nullptr, *(First.EntryPath + TEXT(".") + FPackageName::GetLongPackageAssetName(First.EntryPath)));
    auto* Record = LoadObject<UBlueprint>(nullptr, *(First.RecordPath + TEXT(".SG_Trace")));
    if (!BP || !BP->GeneratedClass || BP->Status == BS_Error || BP->ParentClass != AActor::StaticClass() ||
        !Record || !Record->GeneratedClass || Record->Status == BS_Error || Record->ParentClass != USaveGame::StaticClass())
        return Fail(TEXT("trace entry or save class"));
    UClass* Class = BP->GeneratedClass;
    auto* Data = FindFProperty<FObjectPropertyBase>(Class, "WatchRecord");
    if (!Data || Data->PropertyClass != Record->GeneratedClass) return Fail(TEXT("trace record reference"));
    for (const auto& Mod : Sources)
    {
        auto* Field = FindFProperty<FObjectPropertyBase>(Class, Mod.Key("WatchTarget"));
        auto* Callback = Class->FindFunctionByName(Mod.Key("WatchTriggered"));
        if (!Field || Field->PropertyClass != Mod.Target || !Callback || !Callback->Script.Num())
            return Fail(TEXT("trace target or callback bytecode"));
    }
    FEditorScriptExecutionGuard Guard;
    auto* Instance = NewObject<UGameInstance>(GEngine);
    Instance->InitializeStandalone(TEXT("DRGTraceCheck"));
    auto* World = Instance->GetWorld();
    World->InitializeActorsForPlay(FURL());
    const FString Slot = TEXT("DRGTraceQA_") + FGuid::NewGuid().ToString();
    const bool Passed = ExerciseTrace(World, Class, Sources, Slot);
    Instance->Shutdown();
    World->DestroyWorld(false);
    GEngine->DestroyWorldContext(World);
    World->MarkObjectsPendingKill();
    if (Game::DoesSaveGameExist(Slot, 0) && !Game::DeleteGameInSlot(Slot, 0)) return Fail(TEXT("trace temporary slot"));
    return Passed;
}

bool Verify(const Recipe& Mod)
{
    const FString Output = FPaths::ProjectSavedDir() / TEXT("Modkit") / Mod.Id / TEXT("WatchEvents.sav");
    if (Mod.Capture() && !IFileManager::Get().Delete(*Output, false)) return Fail(TEXT("clear previous SDK capture"));
    auto Asset = [](const FString& Path) { return Path + TEXT(".") + FPackageName::GetLongPackageAssetName(Path); };
    auto* Widget = LoadObject<UWidgetBlueprint>(nullptr, *Asset(Mod.PanelPath));
    auto* Class = Widget ? Cast<UWidgetBlueprintGeneratedClass>(Widget->GeneratedClass) : nullptr;
    if (!Class || Widget->Status == BS_Error || !CheckPanel(Widget->WidgetTree, Mod) ||
        !CheckPanel(Class->GetWidgetTreeArchetype(), Mod)) return Fail(TEXT("reloaded widget tree or recipe"));
    auto* Defaults = Class->GetDefaultObject<UUserWidget>();
    if (Defaults->bIsFocusable || Defaults->GetVisibility() != ESlateVisibility::HitTestInvisible) return Fail(TEXT("input visibility"));
    auto* BP = LoadObject<UBlueprint>(nullptr, *Asset(Mod.EntryPath));
    if (!CheckEntry(BP, Class, Mod)) return Fail(TEXT("reloaded entry, bytecode or reflection member"));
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
    Instance->InitializeStandalone(TEXT("DRGWatchCheck"));
    auto* World = Instance->GetWorld();
    World->InitializeActorsForPlay(FURL());
    const FString Slot = Mod.Capture() ? TEXT("DRGWatchQA_") + FGuid::NewGuid().ToString() : FString();
    const bool Passed = Exercise(World, BP->GeneratedClass, Mod, Slot);
    Instance->Shutdown();
    World->DestroyWorld(false);
    GEngine->DestroyWorldContext(World);
    World->MarkObjectsPendingKill();
    if (Mod.Capture() && Game::DoesSaveGameExist(Slot, 0) && !Game::DeleteGameInSlot(Slot, 0))
        return Fail(TEXT("remove temporary capture slot"));
    return Passed;
}
}
