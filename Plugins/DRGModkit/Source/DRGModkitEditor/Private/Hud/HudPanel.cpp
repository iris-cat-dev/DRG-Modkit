#include "Hud.h"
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
#include "Components/SizeBox.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "Misc/PackageName.h"
#include "UObject/MetaData.h"
#include "WidgetBlueprint.h"

namespace DRGHud
{
using namespace DRGModkit;

static UWidgetBlueprint* NewWidget(const FString& Path, UClass* Parent)
{
    return Cast<UWidgetBlueprint>(FKismetEditorUtilities::CreateBlueprint(Parent, CreatePackage(*Path),
        *FPackageName::GetLongPackageAssetName(Path), BPTYPE_Normal, UWidgetBlueprint::StaticClass(),
        UWidgetBlueprintGeneratedClass::StaticClass()));
}

// Only the verified class, CanvasPanel member and group identity. Never save over a real HUD.
bool Declarations(Recipe& Mod, bool VerifyOnly)
{
    static const FName Marker(TEXT("DRGModkitVirtual"));
    const FString MainPath = TEXT("/Game/UI/MainOnscreenHUD/HUD_Main");
    const FString GroupPath = TEXT("/Game/UI/HUDVisibility/HG_Objectives");
    auto Existing = [VerifyOnly](const FString& Path, UObject*& Asset)
    {
        const FString Name = FPackageName::GetLongPackageAssetName(Path);
        if (!FPackageName::DoesPackageExist(Path)) return !VerifyOnly && CanCreatePackage(Path);
        auto* Package = LoadPackage(nullptr, *Path, LOAD_NoRedirects);
        Asset = Package ? FindObjectFast<UObject>(Package, *Name) : nullptr;
        auto* Meta = Package ? FindObjectFast<UMetaData>(Package, FName(NAME_PackageMetaData)) : nullptr;
        const FString* Tag = Meta ? Meta->RootMetaDataMap.Find(Marker) : nullptr;
        return Tag && *Tag == TEXT("1") && Asset && Meta->GetValue(Asset, Marker) == TEXT("1");
    };
    auto Store = [](UObject* Asset)
    {
        auto* Meta = Asset->GetOutermost()->GetMetaData();
        Meta->RootMetaDataMap.Add(Marker, TEXT("1"));
        Meta->SetValue(Asset, Marker, TEXT("1"));
        return Save(Asset);
    };
    UObject* MainAsset = nullptr;
    UClass* Parent = FSD(TEXT("FSDMainHUDWidget"));
    UClass* Visibility = FSD(TEXT("HUDVisibilityGroup"));
    if (!Existing(MainPath, MainAsset) || !Existing(GroupPath, Mod.Group) || (Mod.Group && Mod.Group->GetClass() != Visibility))
    {
        UE_LOG(LogTemp, Error, TEXT("Missing or conflicting native HUD declarations; refusing to replace HUD_Main or HG_Objectives"));
        return false;
    }
    auto* Main = Cast<UWidgetBlueprint>(MainAsset);
    if (!MainAsset)
    {
        Main = NewWidget(MainPath, Parent);
        if (!Main || !Main->WidgetTree) return false;
        auto* Canvas = Main->WidgetTree->ConstructWidget<UCanvasPanel>(UCanvasPanel::StaticClass(), "AllCameraModes");
        Canvas->bIsVariable = true;
        Main->WidgetTree->RootWidget = Canvas;
        if (!CompileBlueprint(Main) || !Store(Main)) return false;
    }
    Mod.MainClass = Main ? Main->GeneratedClass : nullptr;
    auto* Field = Mod.MainClass ? FindFProperty<FObjectPropertyBase>(Mod.MainClass, "AllCameraModes") : nullptr;
    if (!Field || Field->PropertyClass != UCanvasPanel::StaticClass() || !Field->HasAnyPropertyFlags(CPF_BlueprintVisible) ||
        Main->Status == BS_Error || Mod.MainClass->GetSuperClass() != Parent)
    {
        UE_LOG(LogTemp, Error, TEXT("HUD_Main must declare FSDMainHUDWidget.AllCameraModes (CanvasPanel)"));
        return false;
    }
    if (!Mod.Group)
    {
        Mod.Group = NewObject<UObject>(CreatePackage(*GroupPath), Visibility, TEXT("HG_Objectives"), RF_Public | RF_Standalone);
        if (!Store(Mod.Group)) return false;
    }
    return true;
}

UWidgetBlueprint* MakePanel(const Recipe& Mod)
{
    UWidgetBlueprint* BP = NewWidget(Mod.PanelPath, UUserWidget::StaticClass());
    if (!BP || !BP->WidgetTree) return nullptr;
    auto* Tree = BP->WidgetTree;
    auto* Root = Tree->ConstructWidget<UCanvasPanel>();
    Tree->RootWidget = Root;
    Root->SetVisibility(ESlateVisibility::HitTestInvisible);
    auto Fit = [Tree](UWidget* Content, EHorizontalAlignment Side)
    {
        auto* Box = Tree->ConstructWidget<UScaleBox>();
        Box->SetStretch(EStretch::ScaleToFit);
        Box->SetStretchDirection(EStretchDirection::DownOnly);
        auto* Child = CastChecked<UScaleBoxSlot>(Box->AddChild(Content));
        Child->SetHorizontalAlignment(Side);
        Child->SetVerticalAlignment(VAlign_Center);
        return Box;
    };
    const float Scale = Mod.Scale;
    auto* Width = Tree->ConstructWidget<USizeBox>(USizeBox::StaticClass(), "HudCard");
    Width->SetWidthOverride(308.f * Scale);
    auto* Safe = Fit(Width, Mod.Right ? HAlign_Right : HAlign_Left);
    CastChecked<UScaleBoxSlot>(Width->Slot)->SetVerticalAlignment(VAlign_Top);
    auto* Lane = Root->AddChildToCanvas(Safe);
    Lane->SetAnchors(Mod.Area());
    Lane->SetOffsets(FMargin(0.f));
    auto* Frame = Tree->ConstructWidget<UBorder>();
    Frame->SetBrushColor(Mod.Native ? FLinearColor(.025f, .032f, .022f, .88f) : FLinearColor(.01f, .021f, .035f, .9f));
    Frame->SetPadding(FMargin(14.f * Scale, 8.f * Scale));
    Width->AddChild(Frame);
    auto* Stack = Tree->ConstructWidget<UVerticalBox>();
    Frame->AddChild(Stack);
    const FLinearColor Accent = Mod.Native ? FLinearColor(1.f, .63f, .08f) : FLinearColor(.18f, .93f, .8f);
    auto Label = [Tree, Scale](FName Name, const FString& Text, int32 Size, FLinearColor Color, bool Variable)
    {
        auto* Block = Tree->ConstructWidget<UTextBlock>(UTextBlock::StaticClass(), Name);
        Block->bIsVariable = Variable;
        Block->SetText(FText::AsCultureInvariant(Text));
        auto Font = Block->Font;
        Font.Size = FMath::RoundToInt(Size * Scale);
        Block->SetFont(Font);
        Block->SetColorAndOpacity(FSlateColor(Color));
        return Block;
    };
    auto* Header = Tree->ConstructWidget<USizeBox>();
    Header->SetHeightOverride(28.f * Scale);
    Header->AddChild(Fit(Label("HudTitle", Mod.Title, 14, Accent, false), HAlign_Left));
    Stack->AddChildToVerticalBox(Header);
    for (const auto& Line : Mod.Rows)
    {
        // No fixed card height or spacing outside the collapsible line.
        auto* Box = Tree->ConstructWidget<USizeBox>(USizeBox::StaticClass(), Line.Line);
        Box->bIsVariable = true;
        Box->SetVisibility(ESlateVisibility::Collapsed);
        Box->SetHeightOverride(32.f * Scale);
        Stack->AddChildToVerticalBox(Box);
        auto* Pair = Tree->ConstructWidget<UHorizontalBox>();
        Box->AddChild(Pair);
        auto* Left = Pair->AddChildToHorizontalBox(Fit(Label(Line.Caption, Line.Label, 15, FLinearColor(.84f, .88f, .9f), false), HAlign_Left));
        FSlateChildSize Weight(ESlateSizeRule::Fill);
        Weight.Value = 1.5f;
        Left->SetSize(Weight);
        Left->SetPadding(FMargin(0, 0, 10.f * Scale, 0));
        auto* Right = Pair->AddChildToHorizontalBox(Fit(Label(Line.ValueBlock, FString(), 18, FLinearColor::White, true), HAlign_Right));
        Right->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
    }
    if (!CompileBlueprint(BP)) return nullptr;
    auto* Defaults = BP->GeneratedClass->GetDefaultObject<UUserWidget>();
    Defaults->bIsFocusable = false;
    Defaults->SetVisibility(ESlateVisibility::HitTestInvisible);
    return BP;
}
}
