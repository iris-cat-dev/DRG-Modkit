#include "Report/Report.h"
#include "Common/DRGChecks.h"
#include "Blueprint/UserWidget.h"
#include "Engine/World.h"
#include "GameFramework/GameStateBase.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/PlayerState.h"
#include "TimerManager.h"

namespace DRGReport
{
bool Preview(const Recipe& Mod, UUserWidget* Panel)
{
    const TCHAR* Params = FCommandLine::Get();
    if (!FParse::Param(Params, TEXT("Preview"))) return true;
    FString Folder = FPaths::ConvertRelativePathToFull(FPaths::ProjectSavedDir() / TEXT("Modkit") / Mod.Id);
    auto Draw = [&](FIntPoint Size)
    {
        const FString File = Folder / FString::Printf(TEXT("Report-%dx%d.png"), Size.X, Size.Y);
        return DRGChecks::Render(Panel, Size, File);
    };
    FIntPoint Size;
    if (FParse::Value(Params, TEXT("ReportWidth="), Size.X))
        return FParse::Value(Params, TEXT("ReportHeight="), Size.Y) && Draw(Size);
    return Draw({1280, 720}) && Draw({1920, 1080});
}

// Distinct columns make a swapped field visible in the example as well as in the assertions.
int32 FixtureValue(FName Member, int32 Sample)
{
    if (Sample == 0) return 0;
    if (Member == "TotalKills") return Sample * 17;
    if (Member == "TotalMineralsMined") return Sample * 23;
    if (Member == "TotalGoldMined") return Sample * 9;
    if (Member == "TotalMOMsMined") return Sample * 11;
    if (Member == "TotalXPGained") return Sample * 340;
    if (Member == "TotalDeaths") return Sample % 2;
    if (Member == "TotalRevived") return Sample / 2;
    return Sample;
}

namespace Scenario
{
static bool Fail(const TCHAR* Step)
{
    UE_LOG(LogTemp, Error, TEXT("Mission report check failed: %s"), Step);
    return false;
}

static UObject* Object(UObject* Target, FName Name)
{
    return FindFieldChecked<FObjectPropertyBase>(Target->GetClass(), Name)->GetObjectPropertyValue_InContainer(Target);
}

static void Call(UObject* Target, FName Event)
{
    Target->ProcessEvent(Target->FindFunctionChecked(Event), nullptr);
}

template<class T> static const TArray<T>& Column(UObject* Data, FName Name)
{
    return *FindFieldChecked<FArrayProperty>(Data->GetClass(), Name)->ContainerPtrToValuePtr<TArray<T>>(Data);
}

static void Populate(const Recipe& Mod, APlayerState* State, int32 Sample)
{
    UObject* Stats = Object(State, "PlayerStatsComponent");
    for (const Row& Line : Mod.Rows)
    {
        const int32 Value = FixtureValue(Line.Member, Sample);
        if (Line.Fractional) FindFieldChecked<FFloatProperty>(Stats->GetClass(), Line.Member)->SetPropertyValue_InContainer(Stats, float(Value));
        else FindFieldChecked<FIntProperty>(Stats->GetClass(), Line.Member)->SetPropertyValue_InContainer(Stats, Value);
    }
}

static bool Team(const Recipe& Mod, UObject* Data)
{
    const auto& Ids = Column<int32>(Data, "PlayerIds");
    const auto& Names = Column<FString>(Data, "PlayerNames");
    int32 First = Ids.Find(12), Other = Ids.Find(19), Last = Ids.Find(24);
    if (Ids.Num() != 3 || Names.Num() != 3 || First < 0 || Other < 0 || Last < 0 || Names[First] != TEXT("石头") ||
        Names[First] != Names[Other] || Names[Last] != TEXT("Scout")) return false;
    for (const Row& Line : Mod.Rows)
    {
        const auto& Values = Column<float>(Data, Line.Values);
        float Sum = FindFieldChecked<FFloatProperty>(Data->GetClass(), Line.Total)->GetPropertyValue_InContainer(Data);
        const float A = float(FixtureValue(Line.Member, 5)), B = float(FixtureValue(Line.Member, 2));
        if (Values.Num() != 3 || Values[First] != A || Values[Other] != B || Values[Last] != 0.f || Sum != A + B)
            return false;
    }
    return true;
}

static bool Gate(APlayerController* PC, AActor* Entry)
{
    auto* Window = DRGChecks::Window(PC, TEXT("/Game/UI/Menu_MIssionCompleteMK2/WND_MissionComplete_Manager"));
    if (!Window) return Fail(TEXT("synthetic result window"));
    auto Slate = DRGChecks::Prepass(Window);
    FindFieldChecked<FObjectPropertyBase>(Entry->GetClass(), "ReportWindow")->SetObjectPropertyValue_InContainer(Entry, Window);
    PC->bShowMouseCursor = false;
    Call(Entry, "EvaluateWindow");
    if (Object(Entry, "LocalOwner")) return Fail(TEXT("announcement must not mount"));
    PC->bShowMouseCursor = true;
    Call(Entry, "EvaluateWindow");
    if (Object(Entry, "LocalOwner") != PC) return Fail(TEXT("local cursor and matching class"));
    Window->SetVisibility(ESlateVisibility::Collapsed);
    Call(Entry, "EvaluateWindow");
    if (Object(Entry, "LocalOwner")) return Fail(TEXT("hidden window cleanup"));
    Call(Entry, "ObserveReport");
    return !Object(Entry, "ReportWindow");
}

static bool Exercise(const Recipe& Mod, UWorld* World, UClass* Cave, UClass* Rig)
{
    auto Start = [World](UClass* Type)
    {
        auto* Actor = World->SpawnActor<AActor>(Type);
        if (Actor && !Actor->HasActorBegunPlay()) Actor->DispatchBeginPlay();
        return Actor;
    };
    auto* Entry = Start(Cave);
    if (!Entry || Object(Entry, "LocalOwner")) return Fail(TEXT("early cave start"));
    auto* Data = Object(Entry, "ReportData");
    if (!Data || Data == Object(Entry, "SessionRegistry") || Column<int32>(Data, "PlayerIds").Num()) return Fail(TEXT("fresh session"));
    auto* Round = World->SpawnActor<AGameStateBase>(FSD(TEXT("FSDGameState")));
    auto* PC = DRGChecks::AddLocalPlayer(World);
    if (!Round || !PC) return Fail(TEXT("SDK round or player"));
    World->SetGameState(Round);
    auto Miner = [&](int32 Id, const TCHAR* Name, int32 Value)
    {
        auto* State = World->SpawnActor<APlayerState>(FSD(TEXT("FSDPlayerState")));
        State->SetPlayerId(Id);
        State->SetPlayerName(Name);
        Populate(Mod, State, Value);
        Round->AddPlayerState(State);
        return State;
    };
    auto* First = Miner(12, TEXT("石头"), 1);
    auto* Other = Miner(19, TEXT("石头"), 2);
    Miner(31, TEXT("Spectator"), 100)->SetIsOnlyASpectator(true);
    Call(Entry, "ObserveReport");
    if (Column<int32>(Data, "PlayerIds").Num() != 2 || Object(Entry, "LocalOwner")) return Fail(TEXT("late state, spectator exclusion"));
    Round->RemovePlayerState(Other);
    Miner(24, TEXT("Scout"), 0);
    Populate(Mod, First, 5);
    Call(Entry, "ObserveReport");
    if (!Team(Mod, Data)) return Fail(TEXT("last reading after disconnect, id attribution and zero"));
    Round->AddPlayerState(Other);
    Call(Entry, "ObserveReport");
    if (!DRGChecks::Signal(Round, "OnMatchEnded")) return Fail(TEXT("match listener not installed"));
    Populate(Mod, First, 50);
    Call(Entry, "ObserveReport");
    if (!Team(Mod, Data)) return Fail(TEXT("match seal and reordered team"));
    const FTimerHandle Timer = *FindFieldChecked<FStructProperty>(Cave, "ReportTimer")->ContainerPtrToValuePtr<FTimerHandle>(Entry);
    if (!World->GetTimerManager().TimerExists(Timer)) return Fail(TEXT("report timer not started"));
    Entry->RouteEndPlay(EEndPlayReason::LevelTransition);
    if (Object(Entry, "SampleRound") || DRGChecks::Signal(Round, "OnMatchEnded") ||
        World->GetTimerManager().TimerExists(Timer))
        return Fail(TEXT("listener or timer leaked on travel"));
    auto* Desk = Start(Rig);
    if (!Desk || Object(Desk, "ReportData") != Data || !Gate(PC, Desk)) return Fail(TEXT("travel snapshot or UI gate"));
    if (!(Mod.Native ? CheckNative(Mod, World, PC, Desk) : CheckOverlay(Mod, World, PC, Desk))) return Fail(TEXT("panel interaction"));
    Desk->RouteEndPlay(EEndPlayReason::LevelTransition);
    auto* Again = Start(Rig);
    if (!Again || Object(Again, "ReportData")) return Fail(TEXT("results already consumed"));
    Again->RouteEndPlay(EEndPlayReason::Destroyed);
    Round->PlayerArray.Reset();
    auto* Next = Start(Cave);
    if (!Next || Object(Next, "ReportData") == Data || !Object(Next, "ReportData") ||
        Column<int32>(Object(Next, "ReportData"), "PlayerIds").Num()) return Fail(TEXT("new mission did not reset"));
    Round->AddPlayerState(First);
    Call(Next, "ObserveReport");
    FindFieldChecked<FBoolProperty>(Round->GetClass(), "missionAborted")->SetPropertyValue_InContainer(Round, true);
    Call(Next, "ObserveReport");
    Next->RouteEndPlay(EEndPlayReason::LevelTransition);
    auto* Aborted = Start(Rig);
    if (!Aborted || Object(Aborted, "ReportData")) return Fail(TEXT("aborted mission still available"));
    Aborted->RouteEndPlay(EEndPlayReason::Destroyed);
    UE_LOG(LogTemp, Display, TEXT("Report SDK: ids 12/19/24, repeated capture, seal, consume once, reset, abort passed"));
    return true;
}
}

bool Verify(const Recipe& Mod)
{
    auto Load = [&](const TCHAR* Name) -> UClass*
    {
        FString Path = FString::Printf(TEXT("/Game/%s/%s.%s"), *Mod.Id, Name, Name);
        UBlueprint* BP = LoadObject<UBlueprint>(nullptr, *Path);
        return BP && BP->Status != BS_Error ? BP->GeneratedClass.Get() : nullptr;
    };
    UClass* Cave = Load(TEXT("InitCave"));
    UClass* Rig = Load(TEXT("InitSpacerig"));
    if (!Cave || !Rig || !Load(TEXT("WBP_Report")) || !Load(TEXT("BP_ReportData"))) return Scenario::Fail(TEXT("reload"));
    for (UClass* Type : {Cave, Rig})
    {
        auto* Fingerprint = FindFProperty<FStrProperty>(Type, "ReportFingerprint");
        if (!Fingerprint || Fingerprint->GetPropertyValue_InContainer(Type->GetDefaultObject()) != Mod.Fingerprint)
            return Scenario::Fail(TEXT("recipe changed; rebuild report"));
        for (FName Event : {FName("ReceiveBeginPlay"), FName("ReceiveEndPlay"), FName("ObserveReport"), FName("MountReport"), FName("DismissReport")})
        {
            auto* Function = Type->FindFunctionByName(Event);
            if (!Function || !Function->Script.Num()) return Scenario::Fail(TEXT("missing runtime event"));
        }
    }
    return DRGChecks::InWorld([&](UWorld* World) { return Scenario::Exercise(Mod, World, Cave, Rig); }) &&
        DRGChecks::InWorld([](UWorld* World) { return CheckGraphOps(World); });
}
}
