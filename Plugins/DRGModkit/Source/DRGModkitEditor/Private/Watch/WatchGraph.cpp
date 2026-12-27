#include "Watch.h"
#include "ModHub/DRGHub.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintLibrary.h"
#include "Components/ActorComponent.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/GameStateBase.h"
#include "GameFramework/Pawn.h"
#include "GameFramework/PlayerController.h"
#include "K2Node_AddDelegate.h"
#include "K2Node_RemoveDelegate.h"
#include "Kismet/KismetStringLibrary.h"
#include "Kismet/KismetTextLibrary.h"
#include "WidgetBlueprint.h"

namespace DRGWatch
{
using namespace DRGModkit;

// Join alternate execution paths at the current step, not at its successor.
static void Join(Flow& G, Pin Alternate)
{
    Wire(Alternate, Port(G.Out->GetOwningNode(), K2::PN_Execute));
}

static Pin Text(Flow& G, Value Source)
{
    return G.Call(UKismetTextLibrary::StaticClass(), "Conv_StringToText", {{"InString", Source}});
}

static Pin Number(Flow& G, Pin Data, bool Wide = false)
{
    return G.Call(UKismetTextLibrary::StaticClass(), Wide ? "Conv_Int64ToText" : "Conv_IntToText",
        {{"Value", Data}, {"bUseGrouping", "false"}});
}

static void Display(Flow& G, FName Label, Pin Caption)
{
    G.Method(DRGHub::ReadField(G, G.Get("WatchPanel"), Label), "SetText", {{"InText", Caption}});
}

static Pin ReadValue(Flow& G, const Recipe& Mod)
{
    Pin Target = G.Get("WatchTarget");
    return Mod.Getter ? G.Method(Target, Mod.Member) : DRGHub::ReadField(G, Target, Mod.Member);
}

static Pin Reading(Flow& G, const Recipe& Mod)
{
    Pin Data = ReadValue(G, Mod);
    if (Mod.Scalar->IsA<FInt64Property>()) return Number(G, Data, true);
    if (Mod.Scalar->IsA<FIntProperty>()) return Number(G, Data);
    UClass* Strings = UKismetStringLibrary::StaticClass();
    if (Mod.Scalar->IsA<FFloatProperty>()) return Text(G, G.Call(Strings, "Conv_FloatToString", {{"InFloat", Data}}));
    if (Mod.Scalar->IsA<FBoolProperty>()) return Text(G, G.Call(Strings, "Conv_BoolToString", {{"InBool", Data}}));
    return Text(G, G.Call(Strings, "Conv_ByteToString", {{"InByte", Data}}));
}

// Re-resolve the local pawn and its component on every sample, even if the old pawn still lives.
static Pin SelectTarget(Flow& G, UClass* Type, Pin PC, FName Destination)
{
    if (Type->IsChildOf(UActorComponent::StaticClass()))
    {
        Pin Pawn = G.Method(PC, "K2_GetPawn");
        Pin Missing = G.Branch(G.Valid(Pawn));
        G.Set(Destination, G.Component(Pawn, Type));
        Pin Found = G.Out;
        G.Resume(Missing);
        G.Set(Destination, "None");
        return Found;
    }
    Pin Object = nullptr;
    if (Type->IsChildOf(AGameStateBase::StaticClass())) Object = G.Call(Game::StaticClass(), "GetGameState");
    else if (Type->IsChildOf(AGameModeBase::StaticClass())) Object = G.Call(Game::StaticClass(), "GetGameMode");
    else if (Type->IsChildOf(APlayerController::StaticClass())) Object = PC;
    else if (Type->IsChildOf(APawn::StaticClass())) Object = G.Method(PC, "K2_GetPawn");
    else Object = G.Call(Game::StaticClass(), "GetActorOfClass", {{"ActorClass", Type}});
    G.Set(Destination, G.CastTo(Type, Object));
    return nullptr;
}

template<class Node>
static void Listener(Flow& G, const Recipe& Mod, Pin Callback)
{
    auto* Change = G.New<Node>();
    Change->SetFromProperty(Mod.Event, false, Mod.Target);
    Change->AllocateDefaultPins();
    Wire(G.Get("WatchTarget"), Port(Change, K2::PN_Self));
    Wire(Callback, Change->GetDelegatePin());
    G.Step(Change);
}

static Pin WatchEvent(Flow& G, const Recipe& Mod)
{
    auto* E = G.Callback(TEXT("WatchTriggered"), Mod.Event->SignatureFunction);
    G.Resume(Port(E, K2::PN_Then, EGPD_Output));
    if (Mod.Capture()) CaptureEvent(G, Mod, E, ReadValue(G, Mod));
    G.Set("WatchTotal", G.Op("Add_IntInt", G.Get("WatchTotal"), 1));
    return Port(E, UK2Node_Event::DelegateOutputName, EGPD_Output);
}

static void Refresh(Flow& G, const Recipe& Mod, UClass* Panel)
{
    Pin Callback = Mod.Event ? WatchEvent(G, Mod) : nullptr;
    G.CustomEvent("WatchRefresh");
    Pin PC = G.Call(Game::StaticClass(), "GetPlayerController", {{"PlayerIndex", 0}});
    Pin Gone = G.Branch(G.Valid(PC));
    Pin Remote = G.Branch(G.Method(PC, "IsLocalController"));
    Pin Existing = G.Branch(G.Not(G.Valid(G.Get("WatchPanel"))));
    Pin Created = G.Call(UWidgetBlueprintLibrary::StaticClass(), "Create", {{"WidgetType", Panel}, {"OwningPlayer", PC}});
    Pin Failed = G.Branch(G.Valid(Created));
    G.Set("WatchPanel", G.CastTo(Panel, Created));
    G.Set("WatchOwner", PC);
    G.Method(G.Get("WatchPanel"), "AddToViewport", {{"ZOrder", 10}});
    Pin Role = G.Call(Math::StaticClass(), "SelectString", {{"A", "Local server"}, {"B", "Client"}, {"bPickA", G.Sys("IsServer")}});
    Display(G, "WatchRole", Text(G, Role));
    Pin Replaced = G.Branch(G.Op("EqualEqual_ObjectObject", G.Get("WatchOwner"), PC));
    Join(G, Existing);

    Pin Alternate = SelectTarget(G, Mod.Target, PC, Mod.Event ? "WatchNext" : "WatchTarget");
    if (Mod.Event)
    {
        Pin Same = G.Branch(G.Op("NotEqual_ObjectObject", G.Get("WatchTarget"), G.Get("WatchNext")));
        if (Alternate) Join(G, Alternate);
        Pin NoOld = G.Branch(G.Valid(G.Get("WatchTarget")));
        Listener<UK2Node_RemoveDelegate>(G, Mod, Callback);
        G.Set("WatchTarget", G.Get("WatchNext"));
        Join(G, NoOld);
        Pin NoNew = G.Branch(G.Valid(G.Get("WatchTarget")));
        Listener<UK2Node_AddDelegate>(G, Mod, Callback);
        Display(G, "WatchCount", Number(G, G.Get("WatchTotal")));
        Join(G, Same);
        Join(G, NoNew);
    }
    // Never feed an invalid reference through a pure getter or display a stale numeric sample.
    Pin Missing = G.Branch(G.Valid(G.Get("WatchTarget")));
    if (!Mod.Event && Alternate) Join(G, Alternate);
    Display(G, "WatchValue", Reading(G, Mod));
    G.Resume(Missing);
    Display(G, "WatchValue", Text(G, "Not found"));

    G.Event("ReceiveEndPlay");
    G.Sys("K2_ClearAndInvalidateTimerHandle", {{"Handle", G.Get("WatchTimer")}});
    if (Mod.Capture()) EndCapture(G);
    G.Set("WatchOwner", "None");
    for (Pin Release : {Gone, Remote, Failed, Replaced}) Join(G, Release);
    if (Mod.Event)
    {
        Pin NoTarget = G.Branch(G.Valid(G.Get("WatchTarget")));
        Listener<UK2Node_RemoveDelegate>(G, Mod, Callback);
        G.Set("WatchNext", "None");
        Join(G, NoTarget);
    }
    G.Set("WatchTarget", "None");
    G.Branch(G.Valid(G.Get("WatchPanel")));
    G.Method(G.Get("WatchPanel"), "RemoveFromParent");
    G.Set("WatchPanel", "None");
}

bool Generate(const Recipe& Mod)
{
    if (!CanCreatePackage(Mod.EntryPath) || !CanCreatePackage(Mod.PanelPath) ||
        (Mod.Capture() && !CanCreatePackage(Mod.RecordPath))) return false;
    UBlueprint* Record = Mod.Capture() ? BuildRecord(Mod) : nullptr;
    if (Mod.Capture() && !Record) return false;
    auto* Widget = BuildPanel(Mod);
    if (!Widget) return false;
    Flow G(Mod.EntryPath);
    G.Obj("WatchPanel", Widget->GeneratedClass);
    G.Obj("WatchOwner", APlayerController::StaticClass());
    G.Obj("WatchTarget", Mod.Target);
    G.Field("WatchTimer", K2::PC_Struct, FTimerHandle::StaticStruct());
    if (Mod.Event)
    {
        G.Obj("WatchNext", Mod.Target);
        G.Field("WatchTotal", K2::PC_Int);
        if (Record) CaptureFields(G, Mod, Record->GeneratedClass);
    }
    if (!G.Compile()) return false;
    G.Event("ReceiveBeginPlay");
    G.Branch(G.Not(G.Sys("IsDedicatedServer")));
    if (Record) StartCapture(G, Mod, Record->GeneratedClass);
    G.Set("WatchTimer", G.Sys("K2_SetTimer", {{"Object", G.Self()}, {"FunctionName", "WatchRefresh"},
        {"Time", Period}, {"bLooping", "true"}}));
    Refresh(G, Mod, Widget->GeneratedClass);
    return G.Compile() && (!Record || Save(Record)) && Save(Widget) && Save(G.BP);
}
}
