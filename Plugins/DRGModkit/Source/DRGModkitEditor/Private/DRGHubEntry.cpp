#include "DRGHub.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintLibrary.h"
#include "Framework/Commands/InputChord.h"
#include "GameFramework/SaveGame.h"
#include "K2Node_ClassDynamicCast.h"
#include "K2Node_InputKey.h"
#include "Kismet/KismetInputLibrary.h"

namespace DRGHub
{
using namespace DRGModkit;

Pin ReadField(Flow& G, Pin Object, FName Name)
{
    auto* Node = G.New<UK2Node_VariableGet>();
    Node->VariableReference.SetExternalMember(Name, CastChecked<UClass>(Object->PinType.PinSubCategoryObject.Get()));
    Node->AllocateDefaultPins();
    Wire(Object, Port(Node, K2::PN_Self));
    return Port(Node, Name, EGPD_Output);
}

void WriteField(Flow& G, Pin Object, FName Name, Value Data)
{
    auto* Node = G.New<UK2Node_VariableSet>();
    Node->VariableReference.SetExternalMember(Name, CastChecked<UClass>(Object->PinType.PinSubCategoryObject.Get()));
    Node->AllocateDefaultPins();
    Wire(Object, Port(Node, K2::PN_Self));
    Data.Apply(Port(Node, Name));
    G.Step(Node);
}

static Pin SoftClass(Flow& G, Value Path)
{
    Pin Soft = G.Sys("MakeSoftClassPath", {{"PathString", Path}});
    return G.Sys("Conv_SoftClassPathToSoftClassRef", {{"SoftClassPath", Soft}});
}

static void ShowGreeting(Flow& G, UClass* Greeting)
{
    G.CustomEvent("ApplyPreferences");
    Pin Old = G.Get("Banner");
    Pin Missing = G.Branch(G.Valid(Old));
    G.Method(Old, "RemoveFromParent");
    Pin Data = G.Get("Preferences");
    G.Branch(ReadField(G, Data, "ShowGreeting"));
    Wire(Missing, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    Pin PC = G.Call(Game::StaticClass(), "GetPlayerController", {{"PlayerIndex", 0}});
    G.Branch(G.Valid(PC));
    Pin Created = G.Call(UWidgetBlueprintLibrary::StaticClass(), "Create", {{"WidgetType", Greeting}, {"OwningPlayer", PC}});
    G.Branch(G.Valid(Created));
    G.Set("Banner", Created);
    Pin Banner = G.Get("Banner");
    Pin Opacity = G.Call(Math::StaticClass(), "FClamp", {{"Value", ReadField(G, Data, "Alpha")}, {"Min", .25f}, {"Max", 1.f}});
    G.Method(Banner, "SetRenderOpacity", {{"InOpacity", Opacity}});
    Pin Index = ReadField(G, Data, "Palette");
    Pin Tint = G.Call(Math::StaticClass(), "SelectColor", {{"A", "(R=0.42,G=1,B=1,A=1)"},
        {"B", "(R=1,G=0.36,B=0.5,A=1)"}, {"bPickA", G.Op("EqualEqual_IntInt", Index, 1)}});
    Tint = G.Call(Math::StaticClass(), "SelectColor", {{"A", "(R=1,G=1,B=1,A=1)"}, {"B", Tint},
        {"bPickA", G.Op("EqualEqual_IntInt", Index, 0)}});
    G.Method(Banner, "SetColorAndOpacity", {{"InColorAndOpacity", Tint}});
    G.Method(Banner, "AddToViewport", {{"ZOrder", 10}});
    G.Sys("RetriggerableDelay", {{"Duration", 4.f}});
    G.Branch(G.Valid(Banner));
    G.Method(Banner, "RemoveFromParent");
}

static bool BindHub(Flow& G, UClass* Settings, const Recipe& Mod)
{
    G.CustomEvent("LoadPreferences");
    Pin Slot = G.Get("PreferenceSlot");
    G.Branch(G.Call(Game::StaticClass(), "DoesSaveGameExist", {{"SlotName", Slot}, {"UserIndex", 0}}));
    Pin Loaded = G.Call(Game::StaticClass(), "LoadGameFromSlot", {{"SlotName", Slot}, {"UserIndex", 0}});
    Pin Data = G.CastTo(Settings, Loaded);
    G.Branch(G.Valid(Data));
    G.Set("Preferences", Data);
    if (!G.Compile()) return false;

    // Probe the already loaded host, not a guessed file. SoftClass.Get() never loads missing packages.
    G.CustomEvent("AttachHub");
    Pin Host = G.Sys("Conv_SoftClassReferenceToClass", {{"SoftClass", SoftClass(G, G.Get("HostClassPath"))}});
    Pin Absent = G.Branch(G.Sys("IsValidClass", {{"Class", Host}}));
    Pin Bridge = G.Sys("LoadClassAsset_Blocking", {{"AssetClass", SoftClass(G, Mod.Root + TEXT("BP_HubBridge.BP_HubBridge_C"))}});
    auto* CastClass = G.New<UK2Node_ClassDynamicCast>();
    CastClass->TargetType = AActor::StaticClass();
    CastClass->SetPurity(true);
    CastClass->AllocateDefaultPins();
    Wire(Bridge, CastClass->GetCastSourcePin());
    Pin ActorClass = CastClass->GetCastResultPin();
    G.Branch(G.Sys("IsValidClass", {{"Class", ActorClass}}));
    Pin Existing = G.Call(Game::StaticClass(), "GetActorOfClass", {{"ActorClass", ActorClass}});
    G.Branch(G.Not(G.Valid(Existing)));
    G.Invoke("LoadPreferences");
    G.Spawn(ActorClass, G.Call(AActor::StaticClass(), "GetTransform"), G.Self());
    // Only the delayed path needs to replace an already displayed default banner.
    G.Branch(G.Op("Greater_IntInt", G.Get("HubAttempts"), 0));
    G.Invoke("ApplyPreferences");
    G.Resume(Absent);
    G.Branch(G.Op("Less_IntInt", G.Get("HubAttempts"), 20));
    G.Set("HubAttempts", G.Op("Add_IntInt", G.Get("HubAttempts"), 1));
    G.Sys("Delay", {{"Duration", .25f}});
    Wire(G.Out, Port(Absent->GetOwningNode(), K2::PN_Execute));
    return G.Compile();
}

UClass* BuildEntry(const Recipe& Mod, UClass* Greeting)
{
    Flow SaveData(Mod.Root + TEXT("SG_Preferences"), USaveGame::StaticClass());
    SaveData.Field("ShowGreeting", K2::PC_Boolean, nullptr, false, TEXT("true"));
    SaveData.Field("Alpha", K2::PC_Float, nullptr, false, TEXT("1.0"));
    SaveData.Field("Palette", K2::PC_Int);
    SaveData.Field("ReplayChord", K2::PC_Struct, FInputChord::StaticStruct());
    if (!SaveData.Finish()) return nullptr;
    UClass* Settings = SaveData.BP->GeneratedClass;
    Flow G(Mod.ActorPath);
    G.Obj("Preferences", Settings);
    G.Obj("Banner", UUserWidget::StaticClass());
    G.Field("PreferenceSlot", K2::PC_String, nullptr, false, Mod.Slot);
    G.Field("HostClassPath", K2::PC_String, nullptr, false, TEXT("/Game/ModHub/Mod_ModHub.Mod_ModHub_C"));
    G.Field("HubAttempts", K2::PC_Int);
    if (!G.Compile()) return nullptr;
    ShowGreeting(G, Greeting);
    if (!BindHub(G, Settings, Mod)) return nullptr;

    G.Event("ReceiveBeginPlay");
    G.Branch(G.Not(G.Sys("IsDedicatedServer")));
    G.Sys("Delay", {{"Duration", .25f}});
    Pin Retry = Port(G.Out->GetOwningNode(), K2::PN_Execute);
    Pin PC = G.Call(Game::StaticClass(), "GetPlayerController", {{"PlayerIndex", 0}});
    Wire(G.Branch(G.Valid(PC)), Retry);
    Wire(G.Branch(G.Method(PC, "IsLocalController")), Retry);
    G.Branch(G.Not(G.Valid(G.Get("Preferences"))));
    G.Set("Preferences", G.CastTo(Settings, G.Call(Game::StaticClass(), "CreateSaveGameObject", {{"SaveGameClass", Settings}})));
    G.Invoke("AttachHub");
    G.Invoke("ApplyPreferences");
    G.Call(AActor::StaticClass(), "EnableInput", {{"PlayerController", PC}});

    auto* Key = G.New<UK2Node_InputKey>();
    Key->InputKey = EKeys::AnyKey;
    Key->bConsumeInput = false;
    Key->AllocateDefaultPins();
    G.Resume(Port(Key, "Pressed", EGPD_Output));
    Pin Chord = ReadField(G, G.Get("Preferences"), "ReplayChord");
    GetDefault<K2>()->SplitPin(Chord, false);
    G.Branch(G.Call(UKismetInputLibrary::StaticClass(), "EqualEqual_KeyKey",
        {{"A", Port(Key, "Key", EGPD_Output)}, {"B", Chord->SubPins[0]}}));
    G.Invoke("ApplyPreferences");
    return G.Finish() ? G.BP->GeneratedClass : nullptr;
}
}
