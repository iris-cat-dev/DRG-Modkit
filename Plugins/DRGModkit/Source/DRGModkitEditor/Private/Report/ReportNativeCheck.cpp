#include "Report.h"
#include "Common/DRGChecks.h"
#include "UI/DRGWidgetBuilder.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintLibrary.h"
#include "Blueprint/WidgetTree.h"
#include "Components/Border.h"
#include "Components/HorizontalBox.h"
#include "Components/HorizontalBoxSlot.h"
#include "Components/ScaleBox.h"
#include "Components/SizeBox.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "Engine/World.h"
#include "GameFramework/GameStateBase.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/PlayerState.h"

namespace DRGReport
{
namespace Native
{
static bool Failure(const TCHAR* Reason)
{
    UE_LOG(LogTemp, Error, TEXT("Native report: %s"), Reason);
    return false;
}

// These are runtime inputs to the saved entry graph, never a tree in the declaration.
struct CardFixture
{
    UUserWidget* Card = nullptr;
    USizeBox* Size = nullptr;
    UBorder* Border = nullptr;
    UHorizontalBox* Stats = nullptr;
    UTextBlock* Numbers[4] = {};
    APlayerState* State = nullptr;
    float BaseHeight = 0.f;

    void Bind(APlayerState* Player)
    {
        FindFieldChecked<FObjectProperty>(Card->GetClass(), "PlayerState")->SetObjectPropertyValue_InContainer(Card, Player);
    }

    bool Create(const Recipe& Mod, UWorld* World, APlayerController* PC, APlayerState* Player, float Height)
    {
        Card = UWidgetBlueprintLibrary::Create(World, Mod.CardClass, PC);
        State = Player;
        if (!State || !Card || !Card->WidgetTree) return false;
        Bind(State);
        BaseHeight = Height;
        auto* Tree = Card->WidgetTree;
        DRGUI::WidgetBuilder UI(Tree);
        Size = Tree->ConstructWidget<USizeBox>();
        Tree->RootWidget = Size;
        Size->SetWidthOverride(400.f);
        Size->SetHeightOverride(Height);
        auto* Face = UI.Frame(FLinearColor(.054f, .060f, .054f), FMargin(0.f));
        Size->SetContent(Face);
        auto* Layout = Tree->ConstructWidget<UVerticalBox>();
        Face->SetContent(Layout);
        auto* Name = Layout->AddChildToVerticalBox(UI.Text(State->GetPlayerName(), 17, FLinearColor(1.f, .68f, .2f)));
        Name->SetPadding(FMargin(14.f, 6.f));
        Border = UI.Frame(FLinearColor(.013f, .017f, .014f), FMargin(10.f, 0.f));
        Border->SetVerticalAlignment(VAlign_Center);
        Layout->AddChildToVerticalBox(Border)->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
        Stats = Tree->ConstructWidget<UHorizontalBox>();
        Border->SetContent(Stats);
        const TCHAR* Labels[] = {TEXT("击杀"), TEXT("采矿"), TEXT("救援"), TEXT("倒地")};
        for (int32 I = 0; I < 4; ++I)
        {
            auto* Pair = Tree->ConstructWidget<UHorizontalBox>();
            auto* Cell = Stats->AddChildToHorizontalBox(Pair);
            Cell->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
            Cell->SetHorizontalAlignment(HAlign_Center);
            auto* Caption = Pair->AddChildToHorizontalBox(UI.Text(Labels[I], 11, FLinearColor(.6f, .63f, .6f)));
            Caption->SetVerticalAlignment(VAlign_Center);
            Caption->SetPadding(FMargin(0.f, 0.f, 5.f, 0.f));
            Numbers[I] = UI.Text(FString::FromInt(14 - I * 4), 16, FLinearColor(.87f, .94f, .83f));
            Numbers[I]->SetShadowColorAndOpacity(FLinearColor::Black);
            Numbers[I]->SetShadowOffset(FVector2D(1.f, 1.f));
            Pair->AddChildToHorizontalBox(Numbers[I]);
        }
        FindFieldChecked<FObjectProperty>(Mod.CardClass, "WindowSizeBox")->SetObjectPropertyValue_InContainer(Card, Size);
        FindFieldChecked<FObjectProperty>(Mod.CardClass, "Border_1")->SetObjectPropertyValue_InContainer(Card, Border);
        FindFieldChecked<FObjectProperty>(Mod.CardClass, "Data_Kills")->SetObjectPropertyValue_InContainer(Card, Numbers[0]);
        return true;
    }

    bool Intact() const
    {
        if (Stats->GetChildrenCount() != 4 || Size->WidthOverride != 400.f || !Size->bOverride_HeightOverride) return false;
        for (int32 I = 0; I < 4; ++I)
            if (Numbers[I]->GetParent() != Stats->GetChildAt(I) || Numbers[I]->GetText().ToString() != FString::FromInt(14 - I * 4)) return false;
        return true;
    }

    bool Restored() const
    {
        return Intact() && Border->GetContent() == Stats && Stats->GetParent() == Border && Size->HeightOverride == BaseHeight;
    }

    bool Mounted(const Recipe& Mod, int32 Expected) const
    {
        auto* Panel = Cast<UUserWidget>(Border->GetContent());
        if (!Intact() || !Panel || Panel->GetClass()->GetOutermost()->GetName() != Mod.PanelPath ||
            Panel->GetOwningPlayer() != Card->GetOwningPlayer() || Panel->bIsFocusable ||
            Panel->GetVisibility() != ESlateVisibility::HitTestInvisible) return false;
        auto* Slot = Cast<USizeBox>(Panel->GetWidgetFromName("NativeStats"));
        auto* RowBox = Cast<UHorizontalBox>(Panel->GetWidgetFromName("AddedStats"));
        if (!Slot || Slot->GetContent() != Stats || Stats->GetParent() != Slot || !RowBox ||
            RowBox->GetChildrenCount() != Mod.Rows.Num() || RowBox->GetDesiredSize().Y <= 0.f ||
            !FMath::IsNearlyEqual(Size->HeightOverride, BaseHeight + 2.f + RowBox->GetDesiredSize().Y)) return false;
        for (const Row& Metric : Mod.Rows)
        {
            auto* Block = Cast<UTextBlock>(Panel->GetWidgetFromName(Metric.Body));
            auto* Pair = Block ? Block->GetParent() : nullptr;
            auto* Label = Pair ? Cast<UTextBlock>(Pair->GetChildAt(0)) : nullptr;
            if (!Label || Label->GetText().ToString() != Metric.Label || !Block ||
                Block->GetText().ToString() != FString::FromInt(FixtureValue(Metric.Member, Expected)) ||
                !(Block->Font == Numbers[0]->Font) || Block->ColorAndOpacity != Numbers[0]->ColorAndOpacity ||
                Block->ShadowOffset != Numbers[0]->ShadowOffset || Block->ShadowColorAndOpacity != Numbers[0]->ShadowColorAndOpacity) return false;
        }
        return true;
    }
};
}

bool CheckNative(const Recipe& Mod, UWorld* World, APlayerController* PC, AActor* Entry)
{
    using Native::Failure;
    auto* Type = Entry->GetClass();
    auto* Owner = FindFProperty<FObjectProperty>(Type, "LocalOwner");
    auto* Mount = Type->FindFunctionByName("MountReport");
    auto* Dismiss = Type->FindFunctionByName("DismissReport");
    if (!Owner || !Mount || !Dismiss || !Mount->Script.Num() || !Dismiss->Script.Num()) return Failure(TEXT("missing card events"));
    auto* Host = UWidgetBlueprintLibrary::Create(World, FSD(TEXT("FSDUserWidget")), PC);
    if (!Host || !Host->WidgetTree) return Failure(TEXT("SDK card host"));
    DRGUI::WidgetBuilder UI(Host->WidgetTree);
    auto* Back = UI.Frame(FLinearColor(.008f, .011f, .009f), FMargin(20.f));
    Host->WidgetTree->RootWidget = Back;
    auto* Stack = Host->WidgetTree->ConstructWidget<UVerticalBox>();
    Back->SetContent(UI.Fit(Stack));
    Stack->AddChildToVerticalBox(UI.Text(TEXT("SDK  /  结算卡样例"), 14, FLinearColor(.7f, .73f, .7f)));
    Native::CardFixture Cards[3];
    const int32 Ids[] = {19, 24, 12};
    const int32 Values[] = {2, 0, 5};
    auto* Round = World->GetGameState();
    if (!Round) return Failure(TEXT("missing team"));
    auto Player = [Round](int32 Id) -> APlayerState*
    {
        for (auto* Miner : Round->PlayerArray)
            if (IsValid(Miner) && Miner->GetPlayerId() == Id && Miner->IsA(FSD(TEXT("FSDPlayerState")))) return Miner;
        return nullptr;
    };
    for (int32 I = 0; I < 3; ++I)
    {
        if (!Cards[I].Create(Mod, World, PC, Player(Ids[I]), 100.f + I * 4.f)) return Failure(TEXT("card fixture"));
        Stack->AddChildToVerticalBox(Cards[I].Card)->SetPadding(FMargin(0.f, 9.f, 0.f, 0.f));
    }
    auto Slate = DRGChecks::Prepass(Host);
    Owner->SetObjectPropertyValue_InContainer(Entry, PC);
    auto Refresh = [&]() { Entry->ProcessEvent(Mount, nullptr); Host->ForceLayoutPrepass(); };
    Refresh();
    UWidget* Wrappers[] = {Cards[0].Border->GetContent(), Cards[1].Border->GetContent(), Cards[2].Border->GetContent()};
    Refresh();
    for (int32 I = 0; I < 3; ++I)
        if (Cards[I].Border->GetContent() != Wrappers[I] || !Cards[I].Mounted(Mod, Values[I]))
            return Failure(TEXT("identity, original metrics, style, height or duplicate wrapper"));
    if (!Preview(Mod, Host)) return false;

    // Recycle two same-name cards in the opposite order. Neither the name nor the
    // widget enumeration index can identify their different snapshots.
    Cards[0].Bind(Cards[2].State);
    Cards[2].Bind(Cards[0].State);
    Refresh();
    if (!Cards[0].Mounted(Mod, 5) || !Cards[2].Mounted(Mod, 2) ||
        Cards[0].Border->GetContent() != Wrappers[0] || Cards[2].Border->GetContent() != Wrappers[2])
        return Failure(TEXT("same-name card rebind"));
    auto* Spectator = Player(31);
    if (!Spectator) return Failure(TEXT("missing excluded spectator"));
    Cards[2].Bind(Spectator);
    Cards[1].Card->SetVisibility(ESlateVisibility::Hidden);
    Cards[0].Card->RemoveFromParent();
    Refresh();
    for (const auto& Fixture : Cards)
        if (!Fixture.Restored()) return Failure(TEXT("detached, hidden or unknown player must restore the card"));

    // A different mod already owns this border. Even if the kills block can still
    // be found further down the tree, neither that wrapper nor its height is ours.
    auto* Foreign = Cards[1].Card->WidgetTree->ConstructWidget<UBorder>();
    Foreign->SetContent(Cards[1].Stats);
    Cards[1].Border->SetContent(Foreign);
    Cards[1].Card->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
    Cards[2].Bind(Cards[0].State);
    Stack->AddChildToVerticalBox(Cards[0].Card);
    Host->ForceLayoutPrepass();
    Refresh();
    Refresh();
    if (Cards[1].Border->GetContent() != Foreign || Foreign->GetContent() != Cards[1].Stats ||
        Cards[1].Size->HeightOverride != Cards[1].BaseHeight || !Cards[0].Mounted(Mod, 5) || !Cards[2].Mounted(Mod, 2))
        return Failure(TEXT("remount or foreign layout guard"));
    Entry->ProcessEvent(Dismiss, nullptr);
    Owner->SetObjectPropertyValue_InContainer(Entry, nullptr);
    if (!Cards[0].Restored() || !Cards[2].Restored() || Cards[1].Border->GetContent() != Foreign || !Cards[1].Intact())
        return Failure(TEXT("dismissal changed card content or height"));
    UE_LOG(LogTemp, Display, TEXT("Native report SDK: 3 reordered cards, same-name rebind, zero, recycle, layout guard and dismissal"));
    return true;
}
}
