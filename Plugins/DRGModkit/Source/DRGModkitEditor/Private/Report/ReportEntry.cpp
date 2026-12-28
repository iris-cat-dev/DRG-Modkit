#include "Report/Report.h"
#include "Common/DRGSessionData.h"
#include "GameFramework/PlayerController.h"
#include "Kismet/KismetStringLibrary.h"

namespace DRGReport
{
static Pin IsReportWindow(Flow& G, Pin Window)
{
    Pin Class = G.Call(Game::StaticClass(), "GetObjectClass", {{"Object", Window}});
    Pin Ref = G.Sys("Conv_ClassToSoftClassReference", {{"Class", Class}});
    Pin Path = G.Sys("Conv_SoftClassReferenceToString", {{"SoftClassReference", Ref}});
    Pin Result = nullptr;
    for (const TCHAR* Name : {TEXT("WND_MissionComplete_Manager"), TEXT("SCREEN_MissionComplete_Regular"), TEXT("SCREEN_MissionComplete_DeepDive")})
    {
        FString Expected = FString::Printf(TEXT("/Game/UI/Menu_MIssionCompleteMK2/%s.%s_C"), Name, Name);
        Pin Match = G.Call(UKismetStringLibrary::StaticClass(), "EqualEqual_StrStr", {{"A", Path}, {"B", Expected}});
        Result = Result ? G.Op("BooleanOR", Result, Match) : Match;
    }
    return Result;
}

static void WindowGate(Flow& G, bool Cave)
{
    G.CustomEvent("EvaluateWindow");
    TArray<Pin> Hide;
    Hide.Add(G.Branch(G.Valid(G.Get("ReportData"))));
    Hide.Add(G.Branch(G.Op("Greater_IntInt", G.ArrayLength(G.Read(G.Get("ReportData"), "PlayerIds")), 0)));
    Pin Window = G.Get("ReportWindow");
    Hide.Add(G.Branch(G.Valid(Window)));
    Hide.Add(G.Branch(G.Method(Window, "IsVisible")));
    Hide.Add(G.Branch(IsReportWindow(G, Window)));
    Pin PC = G.Call(Game::StaticClass(), "GetPlayerController", {{"PlayerIndex", 0}});
    Hide.Add(G.Branch(G.Valid(PC)));
    Hide.Add(G.Branch(G.Method(PC, "IsLocalController")));
    // The original window hides the mouse during the announcement, before Continue appears.
    Hide.Add(G.Branch(G.Read(PC, "bShowMouseCursor")));
    if (Cave) G.Set("Sealed", "true");
    Pin Same = G.Branch(G.Op("NotEqual_ObjectObject", G.Get("LocalOwner"), PC));
    G.Invoke("DismissReport");
    G.Set("LocalOwner", PC);
    G.Invoke("MountReport");
    Wire(Same, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    G.Set("ReportOpen", "true");
    G.Resume(Hide.Pop(false));
    G.Branch(G.Get("ReportOpen"));
    for (Pin In : Hide) Wire(In, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    G.Invoke("DismissReport");
    G.Set("LocalOwner", "None");
    G.Set("ReportOpen", "false");
}

bool BuildEntry(const Recipe& Mod, bool Cave, UObject* Data, UClass* Panel)
{
    Flow G(TEXT("/Game/") + Mod.Id + (Cave ? TEXT("/InitCave") : TEXT("/InitSpacerig")));
    DRGSessionData::Declare(G, Data->GetClass(), "ReportData");
    G.Obj("LocalOwner", APlayerController::StaticClass());
    G.Obj("ReportWindow", FSD(TEXT("WindowWidget")));
    G.Field("ReportOpen", K2::PC_Boolean);
    G.Field("ReportTimer", K2::PC_Struct, FTimerHandle::StaticStruct());
    G.Field("ReportFingerprint", K2::PC_String, nullptr, false, Mod.Fingerprint);
    if (!G.Compile() || (Cave && !CaptureGraph(Mod, G))) return false;
    if (!(Mod.Native ? NativeGraph(Mod, G, Panel) : OverlayGraph(Mod, G, Panel))) return false;
    WindowGate(G, Cave);
    if (!G.Compile()) return false;
    G.CustomEvent("ObserveReport");
    if (Cave) G.Invoke("TrackRound");
    G.Set("ReportWindow", G.Call(FSD(TEXT("GameFunctionLibrary")), "GetTopWindow"));
    G.Invoke("EvaluateWindow");
    G.Set("ReportWindow", "None");
    if (!G.Compile()) return false;
    G.Event("ReceiveBeginPlay");
    G.Branch(G.Not(G.Sys("IsDedicatedServer")));
    if (Cave) DRGSessionData::Begin(G, Data->GetClass(), "ReportData");
    else DRGSessionData::Take(G, Data->GetClass(), "ReportData");
    G.StartTimer("ReportTimer", "ObserveReport", .25f);
    G.Invoke("ObserveReport");
    G.Event("ReceiveEndPlay");
    Pin Reason = Port(G.Out->GetOwningNode(), "EndPlayReason", EGPD_Output);
    G.StopTimer("ReportTimer");
    G.Invoke("DismissReport");
    G.Set("LocalOwner", "None");
    if (Cave)
    {
        G.UnlistenAll();
        G.Set("SampleRound", "None");
        // Only a map transition may hand data to another entry. Abort/destruction isn't a result.
        G.Branch(G.Not(G.EnumEqual(Reason, "LevelTransition")));
        DRGSessionData::Discard(G, "ReportData");
    }
    return DRGSessionData::BindDefaults(G, Data);
}
}
