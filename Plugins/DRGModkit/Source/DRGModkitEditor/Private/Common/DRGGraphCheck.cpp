#include "DRGGraph.h"
#include "DRGChecks.h"
#include "Engine/World.h"
#include "FindInBlueprintManager.h"
#include "Misc/ScopeExit.h"
#include "TimerManager.h"
#include "UObject/Package.h"

namespace DRGModkit
{
namespace GraphCheck
{
static bool Fail(const TCHAR* Step)
{
    UE_LOG(LogTemp, Error, TEXT("Flow check failed: %s"), Step);
    return false;
}

static void Containers(Flow& G)
{
    auto* Event = G.CustomEvent("StoreSample", {{"SampleKey", K2::PC_String}, {"Score", K2::PC_Int}});
    Pin Key = Port(Event, "SampleKey", EGPD_Output);
    Pin Map = G.Get("Scores");
    Pin Items = G.Get("Samples");
    G.MapAdd(Map, Key, Port(Event, "Score", EGPD_Output));
    Pin Found;
    Pin ValuePin = G.MapFind(Map, "alpha", &Found);
    G.Branch(Found);
    G.Branch(G.Op("EqualEqual_IntInt", G.ArrayAdd(Items, ValuePin), 0));
    G.MapAdd(Map, Key, G.Op("Add_IntInt", G.ArrayAt(Items, 0), 3));
    G.ArraySet(Items, 2, ValuePin, true); // re-evaluate the pure lookup after overwrite
    G.ArraySet(Items, 1, 5);
    G.Branch(G.Op("EqualEqual_IntInt", G.ArrayFind(Items, 5), 1));
    G.Branch(G.Op("EqualEqual_IntInt", G.ArrayFind(Items, 10), 2));
    G.Set("StoredScore", G.ArrayAt(Items, 2));
    G.ArrayClear(Items);
    G.Branch(G.Op("EqualEqual_IntInt", G.ArrayLength(Items), 0));
    G.MapAdd(Map, "beta", 1);
    G.Branch(G.MapRemove(Map, Key));
    G.Branch(G.Not(Found));
    Pin Other;
    G.MapFind(Map, "beta", &Other);
    G.Branch(Other);
    G.MapClear(Map);
    G.Branch(G.Not(Other));
    G.Set("ContainersPassed", "true");
}

static bool Build(Flow& G, UClass* Health)
{
    G.ArrayField("Samples", K2::PC_Int);
    G.MapField("Scores", K2::PC_String, K2::PC_Int);
    G.Field("ContainersPassed", K2::PC_Boolean);
    G.Field("SampleText", K2::PC_String);
    G.Field("PulseHandle", K2::PC_Struct, FTimerHandle::StaticStruct());
    for (FName Name : {FName("StoredScore"), FName("Pulses"), FName("ManagedHits"), FName("OtherHits")})
        G.Field(Name, K2::PC_Int);
    G.Obj("Subject", AActor::StaticClass());
    G.Obj("MissingSource", Health);
    G.Obj("HitSource", Health);
    Containers(G);
    G.CustomEvent("SamplePulse");
    G.Set("Pulses", G.Op("Add_IntInt", G.Get("Pulses"), 1));
    if (!G.Compile()) return false;

    G.CustomEvent("StartSample");
    G.Invoke("StoreSample", {{"SampleKey", "alpha"}, {"Score", 7}});
    Pin Role = G.Method(G.Get("Subject"), "GetLocalRole");
    G.Branch(G.EnumEqual(Role, "ROLE_Authority"));
    G.Branch(G.Not(G.EnumEqual(Role, "ROLE_SimulatedProxy")));
    // An optional target is absent. Its teardown must not bypass the next listener or timer.
    Pin Missing = G.Branch(G.Valid(G.Get("MissingSource")));
    G.Listen("MissingSource", "OnHit", TEXT("OptionalHit"), [&](UK2Node_CustomEvent*) { G.Set("ManagedHits", -1); });
    G.Listen("HitSource", "OnHit", TEXT("ManagedHit"), [&](UK2Node_CustomEvent* Event)
    {
        auto* Data = G.BreakStruct(Port(Event, "DamageData", EGPD_Output));
        Pin Target = G.Get("Subject");
        G.Write(Target, "CustomTimeDilation", Port(Data, "DamageModifier", EGPD_Output));
        Pin Label = G.Concat(G.ToString(G.Get("StoredScore")), ":");
        Pin Text = G.ToText(G.Concat(Label, G.ToString(G.Read(Target, "CustomTimeDilation"))));
        G.Set("SampleText", G.ToString(Text));
        G.Set("ManagedHits", G.Op("Add_IntInt", G.Get("ManagedHits"), 1));
    });
    Wire(Missing, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    auto* Other = G.Bind(G.Get("HitSource"), Health, "OnHit", TEXT("OtherHit"));
    G.StartTimer("PulseHandle", "SamplePulse", .1f);
    G.Resume(Port(Other, K2::PN_Then, EGPD_Output));
    G.Set("OtherHits", G.Op("Add_IntInt", G.Get("OtherHits"), 1));
    G.CustomEvent("StopSample");
    G.UnlistenAll();
    G.StopTimer("PulseHandle");
    return G.Compile();
}
}

bool CheckGraphOps(UWorld* World)
{
    FFindInBlueprintSearchManager::Get();
    Flow G(TEXT("/Game/BP_FlowCheck_") + FGuid::NewGuid().ToString(EGuidFormats::Digits));
    auto* Package = G.BP->GetOutermost();
    Package->SetFlags(RF_Transient);
    G.BP->ClearFlags(RF_Standalone);
    G.BP->SetFlags(RF_Transient);
    ON_SCOPE_EXIT { Package->SetDirtyFlag(false); };
    UClass* Health = FSD(TEXT("HealthComponent"));
    if (!GraphCheck::Build(G, Health)) return GraphCheck::Fail(TEXT("compile"));
    UClass* Class = G.BP->GeneratedClass;
    Class->SetFlags(RF_Transient);
    auto* Actor = World->SpawnActor<AActor>(Class);
    if (!Actor) return GraphCheck::Fail(TEXT("spawn"));
    ON_SCOPE_EXIT { Actor->Destroy(); };
    auto* Source = NewObject<UObject>(Actor, Health);
    FindFieldChecked<FObjectPropertyBase>(Class, "HitSource")->SetObjectPropertyValue_InContainer(Actor, Source);
    FindFieldChecked<FObjectPropertyBase>(Class, "Subject")->SetObjectPropertyValue_InContainer(Actor, Actor);
    auto Count = [&](FName Name) { return FindFieldChecked<FIntProperty>(Class, Name)->GetPropertyValue_InContainer(Actor); };
    auto* Handle = FindFieldChecked<FStructProperty>(Class, "PulseHandle")->ContainerPtrToValuePtr<FTimerHandle>(Actor);
    auto& Timers = World->GetTimerManager();
    auto Tick = [&](float Seconds) { ++GFrameCounter; Timers.Tick(Seconds); };
    Actor->ProcessEvent(Actor->FindFunctionChecked("StartSample"), nullptr);
    if (!FindFieldChecked<FBoolProperty>(Class, "ContainersPassed")->GetPropertyValue_InContainer(Actor) || Count("StoredScore") != 10)
        return GraphCheck::Fail(TEXT("event arguments, array or map mutations"));
    const FTimerHandle Active = *Handle;
    if (!Timers.TimerExists(Active)) return GraphCheck::Fail(TEXT("enum branch or timer registration"));
    Tick(0.f);
    Tick(.11f);
    Tick(.11f);
    if (Count("Pulses") != 2) return GraphCheck::Fail(TEXT("looping timer"));
    if (!DRGChecks::Signal(Source, "OnHit", [](UFunction* Signature, void* Params)
    {
        auto* Data = FindFieldChecked<FStructProperty>(Signature, "DamageData");
        FindFieldChecked<FFloatProperty>(Data->Struct, "DamageModifier")->SetPropertyValue_InContainer(Data->ContainerPtrToValuePtr<void>(Params), 1.5f);
    }) || Count("ManagedHits") != 1 || Count("OtherHits") != 1 || Actor->CustomTimeDilation != 1.5f ||
        FindFieldChecked<FStrProperty>(Class, "SampleText")->GetPropertyValue_InContainer(Actor) != TEXT("10:1.5"))
        return GraphCheck::Fail(TEXT("delegate, struct field or conversions"));

    // Stop explicitly with both objects still live, before UE's actor teardown can mask a leak.
    Actor->ProcessEvent(Actor->FindFunctionChecked("StopSample"), nullptr);
    Tick(.25f);
    if (Handle->IsValid() || Timers.TimerExists(Active) || Count("Pulses") != 2)
        return GraphCheck::Fail(TEXT("timer not cleared and invalidated"));
    if (!DRGChecks::Signal(Source, "OnHit") || Count("ManagedHits") != 1 || Count("OtherHits") != 2)
        return GraphCheck::Fail(TEXT("selective unbind"));
    UE_LOG(LogTemp, Display, TEXT("DRG_GRAPH_OPS_OK"));
    return true;
}
}
