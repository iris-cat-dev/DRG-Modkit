#include "Hud.h"
#include "ModHub/DRGHub.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintLibrary.h"
#include "Components/ActorComponent.h"
#include "GameFramework/GameStateBase.h"
#include "GameFramework/Pawn.h"
#include "GameFramework/PlayerController.h"
#include "Kismet/KismetTextLibrary.h"
#include "UObject/MetaData.h"
#include "WidgetBlueprint.h"

namespace DRGHud
{
using namespace DRGModkit;
using DRGHub::ReadField;

static void Join(Flow& G, Pin Other)
{
    if (Other) Wire(Other, Port(G.Out->GetOwningNode(), K2::PN_Execute));
}

static Pin Format(Flow& G, const Row& Line)
{
    Pin Source = G.Get(Line.Source);
    Pin Data = Line.Getter ? G.Method(Source, Line.Member) : ReadField(G, Source, Line.Member);
    UClass* Text = UKismetTextLibrary::StaticClass();
    if (Line.Scalar->IsA<FBoolProperty>()) return G.Call(Text, "Conv_BoolToText", {{"InBool", Data}});
    if (Line.Scalar->IsA<FByteProperty>()) return G.Call(Text, "Conv_ByteToText", {{"Value", Data}});
    if (Line.Scalar->IsA<FFloatProperty>())
        return G.Call(Text, "Conv_FloatToText", {{"Value", Data}, {"MaximumFractionalDigits", 2}, {"bUseGrouping", "false"}});
    return G.Call(Text, Line.Scalar->IsA<FInt64Property>() ? "Conv_Int64ToText" : "Conv_IntToText",
        {{"Value", Data}, {"bUseGrouping", "false"}});
}

static void Sample(Flow& G, const Recipe& Mod)
{
    G.CustomEvent("HudSample");
    G.Branch(G.Valid(G.Get("HudOwner")));
    Pin Previous = nullptr;
    for (const auto& Line : Mod.Rows)
    {
        Pin Player = G.Get("HudOwner");
        Pin NoPawn = nullptr;
        if (Line.Target->IsChildOf(UActorComponent::StaticClass()))
        {
            Pin Pawn = G.Method(Player, "K2_GetPawn");
            NoPawn = G.Branch(G.Valid(Pawn));
            Join(G, Previous);
            G.Set(Line.Source, G.Component(Pawn, Line.Target));
        }
        else
        {
            Pin Object = Player;
            if (Line.Target->IsChildOf(AGameStateBase::StaticClass())) Object = G.Call(Game::StaticClass(), "GetGameState");
            else if (Line.Target->IsChildOf(APawn::StaticClass())) Object = G.Method(Player, "K2_GetPawn");
            G.Set(Line.Source, G.CastTo(Line.Target, Object));
            Join(G, Previous);
        }
        // Availability is independent from the scalar. Never invoke a pure getter on a missing target.
        Pin Missing = G.Branch(G.Valid(G.Get(Line.Source)));
        G.Set(Line.Reading, Format(G, Line));
        G.Set(Line.Present, "true");
        Previous = G.Out;
        G.Resume(Missing);
        G.Set(Line.Source, "None");
        Join(G, NoPawn);
        G.Set(Line.Present, "false");
    }
    G.Invoke("HudPaint");
    Join(G, Previous);
}

static void Paint(Flow& G, const Recipe& Mod)
{
    G.CustomEvent("HudPaint");
    G.Branch(G.Valid(G.Get("HudPanel")));
    Pin Written = nullptr, Same = nullptr, Any = nullptr;
    for (const auto& Line : Mod.Rows)
    {
        Pin Present = G.Get(Line.Present);
        Any = Any ? G.Op("BooleanOR", Any, Present) : Present;
        Pin Hide = G.Branch(Present);
        Join(G, Written);
        Join(G, Same);
        Pin Box = ReadField(G, G.Get("HudPanel"), Line.Line);
        G.Method(Box, "SetVisibility", {{"InVisibility", "HitTestInvisible"}});
        Pin Block = ReadField(G, G.Get("HudPanel"), Line.ValueBlock);
        Pin Text = G.Get(Line.Reading);
        Same = G.Branch(G.Not(G.Call(UKismetTextLibrary::StaticClass(), "EqualEqual_TextText",
            {{"A", G.Method(Block, "GetText")}, {"B", Text}})));
        G.Method(Block, "SetText", {{"InText", Text}});
        Written = G.Out;
        G.Resume(Hide);
        G.Method(Box, "SetVisibility", {{"InVisibility", "Collapsed"}});
    }
    if (Mod.Native) Any = G.Op("BooleanAND", Any, G.Get("HudEnabled"));
    Pin Hidden = G.Branch(Any);
    Join(G, Written);
    Join(G, Same);
    G.Method(G.Get("HudPanel"), "SetVisibility", {{"InVisibility", "HitTestInvisible"}});
    G.Resume(Hidden);
    G.Method(G.Get("HudPanel"), "SetVisibility", {{"InVisibility", "Collapsed"}});
}

static void Detach(Flow& G, const Recipe& Mod)
{
    G.CustomEvent("HudDetach");
    Pin Missing = G.Branch(G.Valid(G.Get("HudPanel")));
    G.Method(G.Get("HudPanel"), "RemoveFromParent");
    G.Set("HudPanel", "None");
    Join(G, Missing);
    G.Set("HudOwner", "None");
    if (Mod.Native) G.Set("HudMain", "None");
    for (const auto& Line : Mod.Rows)
    {
        G.Set(Line.Source, "None");
        G.Set(Line.Present, "false");
    }
}

static void Mount(Flow& G, const Recipe& Mod, UClass* Panel)
{
    G.CustomEvent("HudMount");
    TArray<Pin> Release;
    Pin PC = G.Call(Game::StaticClass(), "GetPlayerController", {{"PlayerIndex", 0}});
    Release.Add(G.Branch(G.Valid(PC)));
    Release.Add(G.Branch(G.Method(PC, "IsLocalController")));
    Pin Canvas = nullptr;
    if (Mod.Native)
    {
        Release.Add(G.Branch(G.Valid(G.Get("HudMain"))));
        Canvas = ReadField(G, G.Get("HudMain"), "AllCameraModes");
        Release.Add(G.Branch(G.Valid(Canvas)));
    }
    Pin Exists = G.Branch(G.Not(G.Valid(G.Get("HudPanel"))));
    Pin Created = G.Call(UWidgetBlueprintLibrary::StaticClass(), "Create", {{"WidgetType", Panel}, {"OwningPlayer", PC}});
    Release.Add(G.Branch(G.Valid(Created)));
    G.Set("HudPanel", G.CastTo(Panel, Created));
    G.Set("HudOwner", PC);
    if (Mod.Native)
    {
        Pin Slot = G.Method(Canvas, "AddChildToCanvas", {{"Content", G.Get("HudPanel")}});
        Release.Add(G.Branch(G.Valid(Slot)));
        G.Method(Slot, "SetAnchors", {{"InAnchors", "(Minimum=(X=0,Y=0),Maximum=(X=1,Y=1))"}});
        G.Method(Slot, "SetOffsets", {{"InOffset", "(Left=0,Top=0,Right=0,Bottom=0)"}});
    }
    else G.Method(G.Get("HudPanel"), "AddToViewport", {{"ZOrder", 10}});
    Release.Add(G.Branch(G.Op("EqualEqual_ObjectObject", G.Get("HudOwner"), PC)));
    Join(G, Exists);
    if (Mod.Native) Release.Add(G.Branch(G.Op("EqualEqual_ObjectObject", G.Method(G.Get("HudPanel"), "GetParent"), Canvas)));
    G.Invoke("HudSample");
    G.Resume(Release.Pop(false));
    G.Invoke("HudDetach");
    for (Pin Path : Release) Join(G, Path);
}

static void Lifecycle(Flow& G, const Recipe& Mod)
{
    G.Event("ReceiveBeginPlay");
    G.Branch(G.Not(G.Sys("IsDedicatedServer")));
    G.Set("HudTimer", G.Sys("K2_SetTimer", {{"Object", G.Self()}, {"FunctionName", "HudRefresh"}, {"Time", Period}, {"bLooping", "true"}}));
    G.Event("ReceiveEndPlay");
    G.Sys("K2_ClearAndInvalidateTimerHandle", {{"Handle", G.Get("HudTimer")}});
    G.Invoke("HudDetach");
    G.CustomEvent("HudRefresh");
    if (!Mod.Native)
    {
        G.Invoke("HudMount");
        return;
    }
    Pin PC = G.Call(Game::StaticClass(), "GetPlayerController", {{"PlayerIndex", 0}});
    Pin Gone = G.Branch(G.Valid(PC));
    Pin Remote = G.Branch(G.Method(PC, "IsLocalController"));
    Pin Hud = G.CastTo(FSD(TEXT("FSDHUD")), G.Method(PC, "GetHUD"));
    Pin Absent = G.Branch(G.Valid(Hud));
    Pin Missing = G.Branch(G.Valid(G.Get("HudGroup")));
    G.Set("HudMain", G.CastTo(Mod.MainClass, G.Method(Hud, "GetHUDWidget")));
    // Do not change a visibility group or retain a registration in its global data asset.
    G.Set("HudEnabled", G.Op("BooleanAND", G.Method(Hud, "GetHUDVisible"), G.Method(G.Get("HudGroup"), "IsGroupVisible")));
    G.Invoke("HudMount");
    G.Resume(Gone);
    G.Invoke("HudDetach");
    for (Pin Path : {Remote, Absent, Missing}) Join(G, Path);
}

bool Generate(const Recipe& Mod)
{
    if (!CanCreatePackage(Mod.EntryPath) || !CanCreatePackage(Mod.PanelPath)) return false;
    auto* Widget = MakePanel(Mod);
    if (!Widget) return false;
    Flow G(Mod.EntryPath);
    G.Obj("HudPanel", Widget->GeneratedClass);
    G.Obj("HudOwner", APlayerController::StaticClass());
    G.Field("HudTimer", K2::PC_Struct, FTimerHandle::StaticStruct());
    if (Mod.Native)
    {
        G.Obj("HudMain", Mod.MainClass);
        G.Obj("HudGroup", Mod.Group->GetClass());
        G.Field("HudEnabled", K2::PC_Boolean);
    }
    for (const auto& Line : Mod.Rows)
    {
        G.Obj(Line.Source, Line.Target);
        G.Field(Line.Present, K2::PC_Boolean);
        G.Field(Line.Reading, K2::PC_Text);
    }
    if (!G.Compile()) return false;
    Paint(G, Mod);
    Detach(G, Mod);
    if (!G.Compile()) return false;
    Sample(G, Mod);
    if (!G.Compile()) return false;
    Mount(G, Mod, Widget->GeneratedClass);
    if (!G.Compile()) return false;
    Lifecycle(G, Mod);
    if (!G.Compile()) return false;
    if (Mod.Native)
    {
        UClass* Class = G.BP->GeneratedClass;
        auto* Group = FindFProperty<FObjectPropertyBase>(Class, "HudGroup");
        if (!Group) return false;
        Group->SetObjectPropertyValue_InContainer(Class->GetDefaultObject(), Mod.Group);
    }
    G.BP->GetOutermost()->GetMetaData()->SetValue(G.BP, TEXT("DRGModkitHudRecipe"), *Mod.Fingerprint);
    return Save(Widget) && Save(G.BP);
}
}
