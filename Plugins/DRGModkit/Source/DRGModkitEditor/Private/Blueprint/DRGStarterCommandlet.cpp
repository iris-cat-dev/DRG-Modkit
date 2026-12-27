#include "DRGStarterCommandlet.h"
#include "Common/DRGGraph.h"
#include "ModHub/DRGHub.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintGeneratedClass.h"
#include "Blueprint/WidgetBlueprintLibrary.h"
#include "Blueprint/WidgetTree.h"
#include "Components/Border.h"
#include "Components/CanvasPanel.h"
#include "Components/CanvasPanelSlot.h"
#include "Components/ScaleBox.h"
#include "Components/TextBlock.h"
#include "Engine/GameInstance.h"
#include "Engine/LatentActionManager.h"
#include "Engine/World.h"
#include "FindInBlueprintManager.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/Paths.h"
#include "Serialization/JsonSerializer.h"
#include "WidgetBlueprint.h"

DEFINE_LOG_CATEGORY_STATIC(LogDRGStarter, Log, All);

namespace DRGStarter
{
using namespace DRGModkit;

constexpr float DisplaySeconds = 4.f;

static bool IsModId(const FString& Id)
{
    if (Id.IsEmpty() || Id.Len() > 40) return false;
    for (int32 Index = 0; Index < Id.Len(); ++Index)
    {
        const TCHAR C = Id[Index];
        if ((C >= 'a' && C <= 'z') || (C >= 'A' && C <= 'Z')) continue;
        if (Index == 0 || (C != '_' && !(C >= '0' && C <= '9'))) return false;
    }
    return true;
}

static bool ReadRecipe(const FString& Id, FString& Message, DRGHub::Recipe* Hub)
{
    const FString File = FPaths::ProjectDir() / TEXT("Mods") / (Id + TEXT(".json"));
    FString Source;
    if (!FFileHelper::LoadFileToString(Source, *File))
    {
        UE_LOG(LogDRGStarter, Error, TEXT("Cannot read %s"), *File);
        return false;
    }
    auto Reader = TJsonReaderFactory<>::Create(Source);
    TSharedPtr<FJsonObject> Json;
    if (!FJsonSerializer::Deserialize(Reader, Json) || !Json.IsValid())
    {
        UE_LOG(LogDRGStarter, Error, TEXT("Invalid JSON in %s: %s"), *File, *Reader->GetErrorMessage());
        return false;
    }
    if (!Json->HasTypedField<EJson::String>(TEXT("message")) ||
        !Json->TryGetStringField(TEXT("message"), Message) || Message.TrimStartAndEnd().IsEmpty())
    {
        UE_LOG(LogDRGStarter, Error, TEXT("Expected a non-empty string field 'message' in %s"), *File);
        return false;
    }
    if (Hub)
    {
        const TSharedPtr<FJsonObject>* Config = nullptr;
        if (!Json->TryGetObjectField(TEXT("hub"), Config) ||
            !(*Config)->TryGetStringField(TEXT("title"), Hub->Title) ||
            !(*Config)->TryGetStringField(TEXT("author"), Hub->Author) ||
            !(*Config)->TryGetStringField(TEXT("version"), Hub->Version) ||
            !DRGHub::ReadSettings(**Config, Hub->Settings)) return false;
    }
    return true;
}

static UWidgetBlueprint* MakeGreeting(const FString& Path, const FString& Message)
{
    auto* BP = Cast<UWidgetBlueprint>(FKismetEditorUtilities::CreateBlueprint(
        UUserWidget::StaticClass(), CreatePackage(*Path), *FPackageName::GetLongPackageAssetName(Path),
        BPTYPE_Normal, UWidgetBlueprint::StaticClass(), UWidgetBlueprintGeneratedClass::StaticClass()));
    if (!BP || !BP->WidgetTree)
    {
        UE_LOG(LogDRGStarter, Error, TEXT("Cannot create widget blueprint %s"), *Path);
        return nullptr;
    }
    UWidgetTree* Tree = BP->WidgetTree;
    auto* Canvas = Tree->ConstructWidget<UCanvasPanel>();
    Tree->RootWidget = Canvas;
    Canvas->SetVisibility(ESlateVisibility::HitTestInvisible);

    // Keep the panel above the crosshair. Long greetings shrink rather than clip.
    auto* Fit = Tree->ConstructWidget<UScaleBox>();
    Fit->SetStretch(EStretch::ScaleToFit);
    Fit->SetStretchDirection(EStretchDirection::DownOnly);
    auto* Slot = Canvas->AddChildToCanvas(Fit);
    Slot->SetAnchors(FAnchors(.1f, .14f, .9f, .28f));
    Slot->SetOffsets(FMargin(0.f));
    auto* Panel = Tree->ConstructWidget<UBorder>();
    Panel->SetBrushColor(FLinearColor(.01f, .016f, .02f, .88f));
    Panel->SetPadding(FMargin(24.f, 10.f));
    Fit->AddChild(Panel);
    auto* Label = Tree->ConstructWidget<UTextBlock>(UTextBlock::StaticClass(), TEXT("GreetingText"));
    Label->SetText(FText::AsCultureInvariant(Message));
    Label->SetColorAndOpacity(FSlateColor(FLinearColor(1.f, .72f, .22f)));
    Label->SetJustification(ETextJustify::Center);
    Panel->AddChild(Label);

    if (!CompileBlueprint(BP)) return nullptr;
    auto* Defaults = BP->GeneratedClass->GetDefaultObject<UUserWidget>();
    Defaults->bIsFocusable = false;
    Defaults->SetVisibility(ESlateVisibility::HitTestInvisible);
    return BP;
}

static void BuildEntry(Flow& G, UClass* WidgetClass)
{
    G.Event("ReceiveBeginPlay");
    G.Branch(G.Not(G.Sys("IsDedicatedServer")));
    // Init actors may start before the local player. Re-enter the latent delay,
    // never a synchronous loop, and stop polling as soon as we have an owner.
    G.Sys("Delay", {{"Duration", .25f}});
    Pin Retry = Port(G.Out->GetOwningNode(), K2::PN_Execute);
    Pin PC = G.Call(Game::StaticClass(), "GetPlayerController", {{"PlayerIndex", 0}});
    Wire(G.Branch(G.Valid(PC)), Retry);
    Wire(G.Branch(G.Method(PC, "IsLocalController")), Retry);
    Pin Widget = G.Call(UWidgetBlueprintLibrary::StaticClass(), "Create",
        {{"WidgetType", WidgetClass}, {"OwningPlayer", PC}});
    G.Branch(G.Valid(Widget));
    G.Method(Widget, "AddToViewport", {{"ZOrder", 10}});
    G.Sys("Delay", {{"Duration", DisplaySeconds}});
    G.Branch(G.Valid(Widget));
    G.Method(Widget, "RemoveFromParent");
}

static UEdGraphNode* Linked(UEdGraphNode* Node, FName Name, EEdGraphPinDirection Direction = EGPD_Input)
{
    Pin P = Node ? Node->FindPin(Name, Direction) : nullptr;
    return P && P->LinkedTo.Num() == 1 ? P->LinkedTo[0]->GetOwningNode() : nullptr;
}

static bool Calls(UEdGraphNode* Node, FName Function)
{
    auto* Call = Cast<UK2Node_CallFunction>(Node);
    return Call && Call->GetFunctionName() == Function;
}

static bool CheckEntry(UBlueprint* Entry, UClass* WidgetClass)
{
    if (!Entry || Entry->ParentClass != AActor::StaticClass() || !Entry->GeneratedClass || Entry->Status == BS_Error)
        return false;
    UFunction* Begin = Entry->GeneratedClass->FindFunctionByName("ReceiveBeginPlay");
    UEdGraph* Graph = FBlueprintEditorUtils::FindEventGraph(Entry);
    if (!Begin || !Begin->Script.Num() || !Graph) return false;

    // Follow the actual execution wire, not a count of detached call nodes.
    UEdGraphNode* Start = nullptr;
    for (auto* Node : Graph->Nodes)
    {
        auto* Event = Cast<UK2Node_Event>(Node);
        if (Event && Event->GetFunctionName() == "ReceiveBeginPlay") Start = Event;
    }
    auto Next = [](UEdGraphNode* Node) { return Linked(Node, K2::PN_Then, EGPD_Output); };
    auto* Wait = Next(Next(Start));
    auto* ValidPC = Next(Wait);
    auto* Local = Next(ValidPC);
    auto* Create = Next(Local);
    auto* Add = Next(Next(Create));
    auto* Delay = Next(Add);
    auto* Remove = Next(Next(Delay));
    if (!Calls(Wait, "Delay") || !Calls(Create, "Create") || !Calls(Add, "AddToViewport") ||
        !Calls(Delay, "Delay") || !Calls(Remove, "RemoveFromParent")) return false;

    Pin Type = Create->FindPin(FName(TEXT("WidgetType")), EGPD_Input);
    Pin Duration = Delay->FindPin(FName(TEXT("Duration")), EGPD_Input);
    auto* Owner = Linked(Create, "OwningPlayer");
    auto* IsLocal = Linked(Local, K2::PN_Condition);
    return Type && Type->DefaultObject == WidgetClass && Duration && FCString::Atof(*Duration->DefaultValue) == DisplaySeconds &&
        Calls(Owner, "GetPlayerController") && Calls(IsLocal, "IsLocalController") && Linked(IsLocal, K2::PN_Self) == Owner &&
        Linked(ValidPC, K2::PN_Else, EGPD_Output) == Wait && Linked(Local, K2::PN_Else, EGPD_Output) == Wait &&
        Linked(Add, K2::PN_Self) == Create && Linked(Remove, K2::PN_Self) == Create;
}

static bool CheckGreeting(UWidgetTree* Tree, const FString& Message)
{
    if (!Tree || !Tree->RootWidget || Tree->RootWidget->GetVisibility() != ESlateVisibility::HitTestInvisible)
        return false;
    auto* Label = Tree->FindWidget<UTextBlock>(TEXT("GreetingText"));
    return Label && Label->GetText().ToString().Equals(Message, ESearchCase::CaseSensitive);
}

static bool Verify(const FString& ActorPath, const FString& WidgetPath, const FString& Message)
{
    auto ObjectPath = [](const FString& Path) { return Path + TEXT(".") + FPackageName::GetLongPackageAssetName(Path); };
    auto* BP = LoadObject<UWidgetBlueprint>(nullptr, *ObjectPath(WidgetPath));
    auto* Class = BP ? Cast<UWidgetBlueprintGeneratedClass>(BP->GeneratedClass) : nullptr;
    if (!Class || BP->Status == BS_Error || !CheckGreeting(BP->WidgetTree, Message) ||
        !CheckGreeting(Class->GetWidgetTreeArchetype(), Message))
    {
        UE_LOG(LogDRGStarter, Error, TEXT("%s: invalid widget, input visibility or GreetingText message mismatch"), *WidgetPath);
        return false;
    }
    auto* Defaults = Class->GetDefaultObject<UUserWidget>();
    if (Defaults->bIsFocusable || Defaults->GetVisibility() != ESlateVisibility::HitTestInvisible)
    {
        UE_LOG(LogDRGStarter, Error, TEXT("%s: widget may intercept input"), *WidgetPath);
        return false;
    }
    auto* Entry = LoadObject<UBlueprint>(nullptr, *ObjectPath(ActorPath));
    if (!CheckEntry(Entry, Class))
    {
        UE_LOG(LogDRGStarter, Error, TEXT("%s: invalid Actor bytecode or broken local-player / widget / removal chain"), *ActorPath);
        return false;
    }
    // Run the serialized graph, not a second implementation of its branching.
    // A late player must leave exactly one outstanding wait, not zero or a fan-out.
    FEditorScriptExecutionGuard Guard;
    auto* Instance = NewObject<UGameInstance>(GEngine);
    Instance->InitializeStandalone(TEXT("DRGStarterCheck"));
    auto* World = Instance->GetWorld();
    auto* Actor = World->SpawnActor<AActor>(Entry->GeneratedClass);
    if (!Actor || World->GetFirstPlayerController())
    {
        UE_LOG(LogDRGStarter, Error, TEXT("Could not create an isolated world without a player"));
        return false;
    }
    Actor->ProcessEvent(Actor->FindFunctionChecked(TEXT("ReceiveBeginPlay")), nullptr);
    auto& Actions = World->GetLatentActionManager();
    for (int32 Frame = 0; Frame < 3; ++Frame)
    {
        Actions.BeginFrame();
        Actions.ProcessLatentActions(Actor, 0.30f);
        if (Actions.GetNumActionsForObject(Actor) != 1)
        {
            UE_LOG(LogDRGStarter, Error, TEXT("Entry did not keep a single wait for a late controller at step %d"), Frame);
            return false;
        }
    }
    UE_LOG(LogDRGStarter, Display, TEXT("DRG_WAIT_OK BeginPlay without controller, 3 delayed updates"));
    return true;
}
}

int32 UDRGStarterCommandlet::Main(const FString& Params)
{
    using namespace DRGStarter;
    FString ModId, Entry, Message;
    if (!FParse::Value(*Params, TEXT("ModId="), ModId) || !IsModId(ModId) ||
        !FParse::Value(*Params, TEXT("Entry="), Entry) ||
        (!Entry.Equals(TEXT("InitCave"), ESearchCase::CaseSensitive) &&
         !Entry.Equals(TEXT("InitSpacerig"), ESearchCase::CaseSensitive)))
    {
        UE_LOG(LogDRGStarter, Error, TEXT("Expected -ModId=[A-Za-z][A-Za-z0-9_]{0,39} -Entry=InitCave|InitSpacerig [-Verify]"));
        return 1;
    }
    const bool WithHub = FParse::Param(*Params, TEXT("ModHub"));
    DRGHub::Recipe Hub;
    if (!ReadRecipe(ModId, Message, WithHub ? &Hub : nullptr)) return 1;
    const FString Root = TEXT("/Game/") + ModId + TEXT("/");
    const FString ActorPath = Root + Entry;
    Hub.ActorPath = ActorPath;
    Hub.Root = Root;
    Hub.Slot = TEXT("DRGModkit_") + ModId + (Hub.Settings.Num() ? TEXT("_settings1") : TEXT("_v1"));
    const FString WidgetPath = Root + TEXT("WBP_Greeting");
    FFindInBlueprintSearchManager::Get();
    if (FParse::Param(*Params, TEXT("Verify")))
    {
        if (WithHub)
        {
            auto* Widget = LoadObject<UWidgetBlueprint>(nullptr, *(WidgetPath + TEXT(".WBP_Greeting")));
            if (!Widget || !CheckGreeting(Widget->WidgetTree, Message) || !DRGHub::Verify(Hub)) return 1;
        }
        else if (!Verify(ActorPath, WidgetPath, Message)) return 1;
        UE_LOG(LogDRGStarter, Display, TEXT("DRG_VERIFY_OK %s %s"), *ActorPath, *WidgetPath);
        return 0;
    }
    if (!CanCreatePackage(ActorPath) || !CanCreatePackage(WidgetPath)) return 1;
    auto* Widget = MakeGreeting(WidgetPath, Message);
    if (!Widget) return 1;
    if (WithHub)
    {
        if (!DRGHub::Generate(Hub, Widget->GeneratedClass) || !Save(Widget)) return 1;
    }
    else
    {
        Flow G(ActorPath);
        BuildEntry(G, Widget->GeneratedClass);
        if (!G.Compile() || !Save(Widget) || !Save(G.BP)) return 1;
    }
    UE_LOG(LogDRGStarter, Display, TEXT("DRG_STARTER_OK %s %s"), *ActorPath, *WidgetPath);
    return 0;
}
