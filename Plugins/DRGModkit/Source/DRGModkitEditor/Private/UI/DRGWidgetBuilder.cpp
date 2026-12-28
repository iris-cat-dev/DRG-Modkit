#include "UI/DRGWidgetBuilder.h"
#include "Common/DRGGraph.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintGeneratedClass.h"
#include "Blueprint/WidgetTree.h"
#include "Brushes/SlateColorBrush.h"
#include "Components/Border.h"
#include "Components/Button.h"
#include "Components/CanvasPanel.h"
#include "Components/CanvasPanelSlot.h"
#include "Components/HorizontalBox.h"
#include "Components/HorizontalBoxSlot.h"
#include "Components/ScaleBox.h"
#include "Components/ScaleBoxSlot.h"
#include "Components/ScrollBox.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "Misc/PackageName.h"
#include "UObject/EnumProperty.h"
#include "WidgetBlueprint.h"

namespace DRGUI
{
using namespace DRGModkit;

const FName SidePanel::Card(TEXT("OverlayCard"));
const FName SidePanel::Collapse(TEXT("OverlayCollapse"));
const FName SidePanel::Expand(TEXT("OverlayExpand"));
const FName SidePanel::Scroll(TEXT("OverlayScroll"));

UWidgetBlueprint* CreateWidgetBlueprint(const FString& Path, UClass* Parent)
{
    if (!CanCreatePackage(Path)) return nullptr;
    if (!Parent) Parent = UUserWidget::StaticClass();
    auto* BP = Cast<UWidgetBlueprint>(FKismetEditorUtilities::CreateBlueprint(Parent, CreatePackage(*Path),
        *FPackageName::GetLongPackageAssetName(Path), BPTYPE_Normal, UWidgetBlueprint::StaticClass(),
        UWidgetBlueprintGeneratedClass::StaticClass()));
    if (!BP || !BP->WidgetTree) return nullptr;
    auto* Graph = FBlueprintEditorUtils::FindEventGraph(BP);
    if (!Graph) return nullptr;
    while (Graph->Nodes.Num()) Graph->Nodes.Last()->DestroyNode();
    return BP;
}

WidgetBuilder::WidgetBuilder(UWidgetTree* InTree, const Theme& InStyle) : Tree(InTree), Style(InStyle) {}

UTextBlock* WidgetBuilder::Text(const FString& Caption, int32 Size, FLinearColor Color, FName Name)
{
    auto* Label = Tree->ConstructWidget<UTextBlock>(UTextBlock::StaticClass(), Name);
    Label->bIsVariable = !Name.IsNone();
    Label->SetVisibility(ESlateVisibility::HitTestInvisible);
    Label->SetText(FText::AsCultureInvariant(Caption));
    Label->Font.Size = Size;
    Label->SetColorAndOpacity(FSlateColor(Color));
    return Label;
}

UBorder* WidgetBuilder::Frame(FLinearColor Color, FMargin Padding, FName Name)
{
    auto* Box = Tree->ConstructWidget<UBorder>(UBorder::StaticClass(), Name);
    Box->bIsVariable = !Name.IsNone();
    Box->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
    Box->SetBrush(FSlateColorBrush(Color));
    Box->SetPadding(Padding);
    return Box;
}

UScaleBox* WidgetBuilder::Fit(UWidget* Content, EHorizontalAlignment Align)
{
    auto* Box = Tree->ConstructWidget<UScaleBox>();
    Box->SetStretch(EStretch::ScaleToFit);
    Box->SetStretchDirection(EStretchDirection::DownOnly);
    auto* Slot = CastChecked<UScaleBoxSlot>(Box->AddChild(Content));
    Slot->SetHorizontalAlignment(Align);
    Slot->SetVerticalAlignment(VAlign_Center);
    return Box;
}

UButton* WidgetBuilder::Button(FName Name, const FString& Caption)
{
    auto* Action = Tree->ConstructWidget<UButton>(UButton::StaticClass(), Name);
    Action->bIsVariable = !Name.IsNone();
    Action->IsFocusable = false;
    Action->WidgetStyle.SetNormal(FSlateColorBrush(Style.Accent)).SetHovered(FSlateColorBrush(Style.Paper))
        .SetPressed(FSlateColorBrush(Style.Pressed)).SetNormalPadding(FMargin(13, 6))
        .SetPressedPadding(FMargin(13, 8, 13, 4));
    Action->AddChild(Text(Caption, Style.CaptionSize, Style.Ink));
    return Action;
}

SidePanel WidgetBuilder::Panel(const FAnchors& Area, const FString& Title, const FString& FoldLabel, const FString& TabLabel)
{
    auto* Root = Tree->ConstructWidget<UCanvasPanel>();
    Tree->RootWidget = Root;
    Root->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
    auto* Card = Frame(Style.Surface, FMargin(0, 0, 0, 14), SidePanel::Card);
    auto* Slot = Root->AddChildToCanvas(Card);
    Slot->SetAnchors(Area);
    Slot->SetOffsets(FMargin(0));
    auto* Tab = Button(SidePanel::Expand, TabLabel);
    Tab->SetVisibility(ESlateVisibility::Collapsed);
    auto* TabSlot = Root->AddChildToCanvas(Tab);
    TabSlot->SetAnchors(FAnchors(Area.Maximum.X, Area.Minimum.Y));
    TabSlot->SetAlignment(FVector2D(1, 0));
    TabSlot->SetOffsets(FMargin(0));
    TabSlot->SetAutoSize(true);

    auto* Stack = Tree->ConstructWidget<UVerticalBox>();
    Card->AddChild(Stack);
    auto* Header = Tree->ConstructWidget<UHorizontalBox>();
    Stack->AddChildToVerticalBox(Header)->SetPadding(FMargin(18, 14, 18, 10));
    Header->AddChildToHorizontalBox(Text(TEXT("///"), Style.TitleSize, Style.Accent))->SetVerticalAlignment(VAlign_Center);
    auto* Heading = Header->AddChildToHorizontalBox(Fit(Text(Title, Style.TitleSize, Style.Paper), HAlign_Left));
    Heading->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
    Heading->SetPadding(FMargin(10, 0));
    Header->AddChildToHorizontalBox(Button(SidePanel::Collapse, FoldLabel))->SetVerticalAlignment(VAlign_Center);

    auto* Fixed = Tree->ConstructWidget<UVerticalBox>();
    Fixed->SetVisibility(ESlateVisibility::HitTestInvisible);
    Stack->AddChildToVerticalBox(Fixed)->SetPadding(FMargin(16, 0, 16, 12));
    auto* Scroll = Tree->ConstructWidget<UScrollBox>(UScrollBox::StaticClass(), SidePanel::Scroll);
    Scroll->bIsVariable = true;
    Scroll->AllowOverscroll = false;
    Scroll->bAllowRightClickDragScrolling = false;
    Scroll->WidgetBarStyle.SetNormalThumbImage(FSlateColorBrush(Style.Accent))
        .SetHoveredThumbImage(FSlateColorBrush(Style.Paper)).SetDraggedThumbImage(FSlateColorBrush(Style.Paper));
    auto* Body = Stack->AddChildToVerticalBox(Scroll);
    Body->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
    Body->SetPadding(FMargin(18, 0, 5, 0));
    auto* Details = Tree->ConstructWidget<UVerticalBox>();
    Scroll->AddChild(Details);
    return {Fixed, Details};
}

UHorizontalBox* WidgetBuilder::SummaryLine(UVerticalBox* Fixed)
{
    auto* Line = Tree->ConstructWidget<UHorizontalBox>();
    Fixed->AddChildToVerticalBox(Line)->SetPadding(FMargin(0, 2));
    return Line;
}

void WidgetBuilder::Metric(UHorizontalBox* Line, const FString& Caption, FName ValueName)
{
    auto* Tile = Frame(Style.Tile, FMargin(5, 5, 5, 8));
    auto* Slot = Line->AddChildToHorizontalBox(Tile);
    Slot->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
    Slot->SetPadding(FMargin(2, 0));
    auto* Column = Tree->ConstructWidget<UVerticalBox>();
    Tile->AddChild(Column);
    Column->AddChildToVerticalBox(Fit(Text(TEXT(""), Style.ValueSize, Style.Accent, ValueName)));
    Column->AddChildToVerticalBox(Fit(Text(Caption, Style.CaptionSize, Style.Paper)));
}

bool WidgetBuilder::Section(UVerticalBox* Details, const FString& Heading, FName BodyName)
{
    // UE 4.27 exposes these in Designer but not through UTextBlock setters.
    auto* Wrap = FindFProperty<FEnumProperty>(UTextLayoutWidget::StaticClass(), "WrappingPolicy");
    auto* Leading = FindFProperty<FFloatProperty>(UTextLayoutWidget::StaticClass(), "LineHeightPercentage");
    if (!Wrap || !Leading) return false;
    auto* Mark = Frame(Style.Accent, FMargin(4, 0, 0, 0));
    auto* Strip = Frame(Style.Band, FMargin(12, 5));
    Strip->AddChild(Fit(Text(Heading, Style.BodySize, Style.Accent), HAlign_Left));
    Mark->AddChild(Strip);
    Details->AddChildToVerticalBox(Mark);
    auto* Body = Text(TEXT(""), Style.BodySize, Style.Paper, BodyName);
    Body->Font.TypefaceFontName = "Regular";
    Body->SetAutoWrapText(true);
    *Wrap->ContainerPtrToValuePtr<ETextWrappingPolicy>(Body) = ETextWrappingPolicy::AllowPerCharacterWrapping;
    Leading->SetPropertyValue_InContainer(Body, 1.2f);
    Details->AddChildToVerticalBox(Body)->SetPadding(FMargin(16, 7, 8, 14));
    return true;
}

bool CompileSidePanel(UWidgetBlueprint* BP)
{
    Flow G(BP);
    if (!G.Compile()) return false;
    G.Event("Construct");
    G.Listen(SidePanel::Collapse, "OnClicked", TEXT("FoldOverlay"), [&](UK2Node_CustomEvent*) {
        G.Method(G.Get(SidePanel::Card), "SetVisibility", {{"InVisibility", "Collapsed"}});
        G.Method(G.Get(SidePanel::Expand), "SetVisibility", {{"InVisibility", "Visible"}});
    });
    G.Listen(SidePanel::Expand, "OnClicked", TEXT("OpenOverlay"), [&](UK2Node_CustomEvent*) {
        G.Method(G.Get(SidePanel::Expand), "SetVisibility", {{"InVisibility", "Collapsed"}});
        G.Method(G.Get(SidePanel::Card), "SetVisibility", {{"InVisibility", "SelfHitTestInvisible"}});
    });
    G.Event("Destruct");
    G.UnlistenAll();
    if (!G.Compile()) return false;
    auto* Defaults = BP->GeneratedClass->GetDefaultObject<UUserWidget>();
    Defaults->bIsFocusable = false;
    Defaults->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
    return true;
}
}
