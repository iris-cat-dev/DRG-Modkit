#include "Watch.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintGeneratedClass.h"
#include "Blueprint/WidgetTree.h"
#include "Components/Border.h"
#include "Components/CanvasPanel.h"
#include "Components/CanvasPanelSlot.h"
#include "Components/HorizontalBox.h"
#include "Components/HorizontalBoxSlot.h"
#include "Components/ScaleBox.h"
#include "Components/ScaleBoxSlot.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "Misc/PackageName.h"
#include "WidgetBlueprint.h"

namespace DRGWatch
{
UWidgetBlueprint* BuildPanel(const Recipe& Mod)
{
    auto* BP = Cast<UWidgetBlueprint>(FKismetEditorUtilities::CreateBlueprint(
        UUserWidget::StaticClass(), CreatePackage(*Mod.PanelPath), *FPackageName::GetLongPackageAssetName(Mod.PanelPath),
        BPTYPE_Normal, UWidgetBlueprint::StaticClass(), UWidgetBlueprintGeneratedClass::StaticClass()));
    if (!BP || !BP->WidgetTree) return nullptr;
    UWidgetTree* Tree = BP->WidgetTree;
    auto* Canvas = Tree->ConstructWidget<UCanvasPanel>();
    Canvas->SetVisibility(ESlateVisibility::HitTestInvisible);
    Tree->RootWidget = Canvas;
    auto* Fit = Tree->ConstructWidget<UScaleBox>();
    Fit->SetStretch(EStretch::ScaleToFit);
    Fit->SetStretchDirection(EStretchDirection::DownOnly);
    auto* Slot = Canvas->AddChildToCanvas(Fit);
    Slot->SetAnchors(FAnchors(.57f, .24f, .98f, .44f));
    Slot->SetOffsets(FMargin(0.f));
    auto* Panel = Tree->ConstructWidget<UBorder>();
    auto* FitSlot = CastChecked<UScaleBoxSlot>(Fit->AddChild(Panel));
    FitSlot->SetHorizontalAlignment(HAlign_Right);
    FitSlot->SetVerticalAlignment(VAlign_Top);
    Panel->SetBrushColor(FLinearColor(.01f, .016f, .022f, .88f));
    Panel->SetPadding(FMargin(15.f, 10.f));
    auto* Column = Tree->ConstructWidget<UVerticalBox>();
    Panel->AddChild(Column);

    const FLinearColor Amber(1.f, .62f, .12f), Paper(.91f, .95f, 1.f), Mint(.32f, 1.f, .78f);
    auto Label = [Tree](FName Name, const FString& Text, int32 Size, FLinearColor Color, bool Variable)
    {
        auto* Block = Tree->ConstructWidget<UTextBlock>(UTextBlock::StaticClass(), Name);
        Block->bIsVariable = Variable;
        Block->SetText(FText::AsCultureInvariant(Text));
        auto Font = Block->Font;
        Font.Size = Size;
        Block->SetFont(Font);
        Block->SetColorAndOpacity(FSlateColor(Color));
        return Block;
    };
    Column->AddChildToVerticalBox(Label("WatchTitle", Mod.Title(), 15, Amber, false))->SetPadding(FMargin(0, 0, 0, 4));
    auto Row = [&](UTextBlock* Left, FName Value)
    {
        auto* Line = Tree->ConstructWidget<UHorizontalBox>();
        Column->AddChildToVerticalBox(Line)->SetPadding(FMargin(0, 1));
        auto* Caption = Line->AddChildToHorizontalBox(Left);
        Caption->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
        Caption->SetVerticalAlignment(VAlign_Center);
        Caption->SetPadding(FMargin(0, 0, 14, 0));
        Line->AddChildToHorizontalBox(Label(Value, TEXT("--"), 16, Mint, true));
    };
    Row(Label("WatchRole", TEXT("--"), 14, Paper, true), "WatchValue");
    if (Mod.Event) Row(Label("WatchSignal", Mod.Event->GetName(), 14, Paper, false), "WatchCount");

    if (!DRGModkit::CompileBlueprint(BP)) return nullptr;
    auto* Defaults = BP->GeneratedClass->GetDefaultObject<UUserWidget>();
    Defaults->bIsFocusable = false;
    Defaults->SetVisibility(ESlateVisibility::HitTestInvisible);
    return BP;
}
}
