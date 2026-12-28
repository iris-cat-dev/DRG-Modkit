#include "Report.h"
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
#include "Kismet/KismetTextLibrary.h"
#include "Misc/PackageName.h"
#include "UObject/MetaData.h"
#include "WidgetBlueprint.h"

namespace DRGReport
{
// The retail WidgetBlueprintGeneratedClass derives directly from UserWidget. Only its
// four public fields are needed for linking. No stock widgets or behavior are authored.
bool NativeDeclaration(Recipe& Mod, bool Verify)
{
    static const FName Marker(TEXT("DRGModkitVirtual"));
    const FString Path = TEXT("/Game/UI/Menu_MIssionCompleteMK2/UI_MissionComplete_CharacterBox");
    const FString Name = FPackageName::GetLongPackageAssetName(Path);
    const struct { FName Name; UClass* Type; } Fields[] = {
        {"PlayerState", FSD(TEXT("FSDPlayerState"))}, {"Data_Kills", UTextBlock::StaticClass()},
        {"Border_1", UBorder::StaticClass()}, {"WindowSizeBox", USizeBox::StaticClass()}
    };
    UWidgetBlueprint* BP = nullptr;
    Mod.CardClass = nullptr;
    if (FPackageName::DoesPackageExist(Path))
    {
        auto* Package = LoadPackage(nullptr, *Path, LOAD_NoRedirects);
        BP = Package ? FindObjectFast<UWidgetBlueprint>(Package, *Name) : nullptr;
        auto* Meta = Package ? FindObjectFast<UMetaData>(Package, FName(NAME_PackageMetaData)) : nullptr;
        const FString* Flag = Meta ? Meta->RootMetaDataMap.Find(Marker) : nullptr;
        if (!BP || !Flag || *Flag != TEXT("1") || Meta->GetValue(BP, Marker) != TEXT("1"))
        {
            UE_LOG(LogTemp, Error, TEXT("Refusing to use or replace non-virtual asset %s"), *Path);
            return false;
        }
    }
    else
    {
        if (Verify)
        {
            UE_LOG(LogTemp, Error, TEXT("Missing report declaration: %s"), *Path);
            return false;
        }
        BP = DRGUI::CreateWidgetBlueprint(Path);
        if (!BP) return false;
        Flow Interface(BP);
        for (const auto& Field : Fields) Interface.Obj(Field.Name, Field.Type);
        if (!Interface.Compile()) return false;
        auto* Meta = BP->GetOutermost()->GetMetaData();
        Meta->RootMetaDataMap.Add(Marker, TEXT("1"));
        Meta->SetValue(BP, Marker, TEXT("1"));
        if (!Save(BP)) return false;
    }
    UClass* Card = BP->GeneratedClass;
    if (!Card || BP->Status == BS_Error || BP->ParentClass != UUserWidget::StaticClass() ||
        Card->GetSuperClass() != BP->ParentClass || Card->GetPathName() != Path + TEXT(".") + Name + TEXT("_C"))
    {
        UE_LOG(LogTemp, Error, TEXT("Expected a UserWidget declaration at %s"), *Path);
        return false;
    }
    for (const auto& Field : Fields)
    {
        auto* Value = FindFProperty<FObjectProperty>(Card, Field.Name);
        if (!Value || Value->PropertyClass != Field.Type || !Value->HasAnyPropertyFlags(CPF_BlueprintVisible))
        {
            UE_LOG(LogTemp, Error, TEXT("Expected %s.%s : %s"), *Path, *Field.Name.ToString(), *Field.Type->GetName());
            return false;
        }
    }
    Mod.CardClass = Card;
    return true;
}

namespace Native
{
constexpr float Gap = 2.f;
}

UClass* NativePanel(const Recipe& Mod)
{
    if (Mod.Rows.Num() < 1 || Mod.Rows.Num() > 2) return nullptr;
    auto* BP = DRGUI::CreateWidgetBlueprint(Mod.PanelPath);
    if (!BP || !BP->WidgetTree) return nullptr;
    auto* Tree = BP->WidgetTree;
    DRGUI::WidgetBuilder UI(Tree);
    auto* Stack = Tree->ConstructWidget<UVerticalBox>();
    Tree->RootWidget = Stack;
    Stack->SetVisibility(ESlateVisibility::HitTestInvisible);
    auto* Original = Tree->ConstructWidget<USizeBox>(USizeBox::StaticClass(), "NativeStats");
    Original->bIsVariable = true;
    Stack->AddChildToVerticalBox(Original);
    auto* Added = Tree->ConstructWidget<UHorizontalBox>(UHorizontalBox::StaticClass(), "AddedStats");
    Added->bIsVariable = true;
    Stack->AddChildToVerticalBox(Added)->SetPadding(FMargin(0.f, Native::Gap, 0.f, 0.f));
    for (const Row& Metric : Mod.Rows)
    {
        auto* Pair = Tree->ConstructWidget<UHorizontalBox>();
        auto* Label = UI.Text(Metric.Label, 13, FLinearColor(1.f, .68f, .2f));
        auto* Caption = Pair->AddChildToHorizontalBox(Label);
        Caption->SetVerticalAlignment(VAlign_Center);
        Caption->SetPadding(FMargin(0.f, 0.f, 6.f, 0.f));
        auto* Block = UI.Text(FString(), 15, FLinearColor::White, Metric.Body);
        Pair->AddChildToHorizontalBox(Block)->SetVerticalAlignment(VAlign_Center);
        auto* Cell = Added->AddChildToHorizontalBox(UI.Fit(Pair, HAlign_Center));
        Cell->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
        Cell->SetPadding(FMargin(4.f, 0.f));
    }
    Flow Widget(BP);
    Widget.Field("NativeHeight", K2::PC_Float);
    if (!Widget.Compile()) return nullptr;
    auto* Defaults = BP->GeneratedClass->GetDefaultObject<UUserWidget>();
    Defaults->bIsFocusable = false;
    Defaults->SetVisibility(ESlateVisibility::HitTestInvisible);
    return Save(BP) ? BP->GeneratedClass : nullptr;
}

namespace Native
{
static Pin Height(Flow& G, Pin Box)
{
    auto* Split = G.New<UK2Node_CallFunction>();
    Split->SetFromFunction(Math::StaticClass()->FindFunctionByName("BreakVector2D"));
    Split->AllocateDefaultPins();
    Wire(G.Method(Box, "GetDesiredSize"), Port(Split, "InVec"));
    return Port(Split, "Y", EGPD_Output);
}

// A read of Border.GetContent() is pure: cache the wrapper *before* moving either
// child. The saved height belongs to that instance, not the enumeration index.
static void Update(const Recipe& Mod, Flow& G, UClass* Panel)
{
    G.CustomEvent("UpdateReportCard");
    Pin Card = G.Get("ReportCard");
    G.Branch(G.Valid(Card));
    Pin Border = G.Read(Card, "Border_1");
    Pin Size = G.Read(Card, "WindowSizeBox");
    G.Branch(G.Valid(Border));
    G.Branch(G.Valid(Size));
    Pin Content = G.Method(Border, "GetContent");
    G.Set("CardExtra", G.CastTo(Panel, Content));
    Pin Extra = G.Get("CardExtra");
    Pin Slot = G.Read(Extra, "NativeStats");
    TArray<Pin> Restore;
    Restore.Add(G.Branch(G.Get("ReportCardsVisible")));
    Restore.Add(G.Branch(G.Valid(G.Get("LocalOwner"))));
    Restore.Add(G.Branch(G.Valid(G.Method(Card, "GetParent"))));
    Restore.Add(G.Branch(G.Method(Card, "IsVisible")));
    Pin State = G.Read(Card, "PlayerState");
    Restore.Add(G.Branch(G.Valid(State)));
    Pin Data = G.Get("ReportData");
    Restore.Add(G.Branch(G.Valid(Data)));
    G.Set("CardDataIndex", G.ArrayFind(G.Read(Data, "PlayerIds"), G.Read(State, "PlayerId")));
    Pin Index = G.Get("CardDataIndex");
    Restore.Add(G.Branch(G.Op("GreaterEqual_IntInt", Index, 0)));
    for (const Row& Metric : Mod.Rows)
        Restore.Add(G.Branch(G.Op("Less_IntInt", Index, G.ArrayLength(G.Read(Data, Metric.Values)))));

    Pin Kills = G.Read(Card, "Data_Kills");
    Restore.Add(G.Branch(G.Valid(Kills)));
    Pin Pair = G.CastTo(UHorizontalBox::StaticClass(), G.Method(Kills, "GetParent"));
    Restore.Add(G.Branch(G.Valid(Pair)));
    Pin Stats = G.CastTo(UHorizontalBox::StaticClass(), G.Method(Pair, "GetParent"));
    Restore.Add(G.Branch(G.Valid(Stats)));
    Pin Attach = G.Branch(G.Valid(Extra));
    // Only refresh a wrapper that still hosts this card's original stat strip.
    G.Branch(G.Op("EqualEqual_ObjectObject", G.Method(Slot, "GetContent"), Stats));
    Pin Refresh = G.Out;
    G.Resume(Attach);
    G.Branch(G.Op("EqualEqual_ObjectObject", Content, Stats));
    G.Branch(G.Op("Greater_FloatFloat", G.Read(Size, "HeightOverride"), 0.f));
    Pin Created = G.Call(UWidgetBlueprintLibrary::StaticClass(), "Create",
        {{"WidgetType", Panel}, {"OwningPlayer", G.Get("LocalOwner")}});
    G.Set("CardExtra", G.CastTo(Panel, Created));
    G.Branch(G.Valid(Extra));
    G.Write(Extra, "NativeHeight", G.Read(Size, "HeightOverride"));
    for (const Row& Metric : Mod.Rows)
    {
        Pin Number = G.Read(Extra, Metric.Body);
        G.Method(Number, "SetFont", {{"InFontInfo", G.Read(Kills, "Font")}});
        G.Method(Number, "SetColorAndOpacity", {{"InColorAndOpacity", G.Read(Kills, "ColorAndOpacity")}});
        G.Method(Number, "SetShadowColorAndOpacity", {{"InShadowColorAndOpacity", G.Read(Kills, "ShadowColorAndOpacity")}});
        G.Method(Number, "SetShadowOffset", {{"InShadowOffset", G.Read(Kills, "ShadowOffset")}});
    }
    G.Method(Slot, "SetContent", {{"Content", Stats}});
    G.Method(Border, "SetContent", {{"Content", Extra}});
    for (const Row& Metric : Mod.Rows)
    {
        Pin Number = G.Read(Extra, Metric.Body);
        Pin Value = G.ArrayAt(G.Read(Data, Metric.Values), Index);
        Pin Text = G.Call(UKismetTextLibrary::StaticClass(), "Conv_FloatToText",
            {{"Value", Value}, {"MaximumFractionalDigits", Metric.Fractional ? 2 : 0}, {"bUseGrouping", "false"}});
        Pin Same = G.Branch(G.Not(G.Call(UKismetTextLibrary::StaticClass(), "EqualEqual_TextText",
            {{"A", G.Method(Number, "GetText")}, {"B", Text}})));
        Wire(Refresh, Port(G.Out->GetOwningNode(), K2::PN_Execute));
        G.Method(Number, "SetText", {{"InText", Text}});
        Refresh = Same;
    }
    G.Method(Extra, "ForceLayoutPrepass");
    Wire(Refresh, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    Pin RowHeight = Height(G, G.Read(Extra, "AddedStats"));
    G.Branch(G.Op("Greater_FloatFloat", RowHeight, 0.f));
    Pin Needed = G.Op("Add_FloatFloat", G.Read(Extra, "NativeHeight"), G.Op("Add_FloatFloat", Gap, RowHeight));
    G.Branch(G.Not(G.Op("EqualEqual_FloatFloat", Needed, G.Read(Size, "HeightOverride"))));
    G.Method(Size, "SetHeightOverride", {{"InHeightOverride", Needed}});

    G.Resume(Restore.Pop(false));
    G.Branch(G.Valid(Extra));
    for (Pin Path : Restore) Wire(Path, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    Pin Original = G.Method(Slot, "GetContent");
    G.Branch(G.Valid(Original));
    G.Method(Size, "SetHeightOverride", {{"InHeightOverride", G.Read(Extra, "NativeHeight")}});
    G.Method(Border, "SetContent", {{"Content", Original}});
}
}

bool NativeGraph(const Recipe& Mod, Flow& G, UClass* Panel)
{
    if (!Mod.CardClass || !Panel || Mod.Rows.Num() < 1 || Mod.Rows.Num() > 2) return false;
    G.Obj("ReportCard", Mod.CardClass);
    G.Obj("CardExtra", Panel);
    G.Field("ReportCardsVisible", K2::PC_Boolean);
    G.Field("CardDataIndex", K2::PC_Int);
    G.Field("CardScanIndex", K2::PC_Int);
    if (!G.Compile()) return false;
    Native::Update(Mod, G, Panel);
    if (!G.Compile()) return false;
    G.CustomEvent("DismissReport");
    G.Branch(G.Get("ReportCardsVisible"));
    G.Set("ReportCardsVisible", "false");
    Pin Hide = G.Out;
    G.CustomEvent("MountReport");
    G.Set("ReportCardsVisible", "true");
    G.Call(UWidgetBlueprintLibrary::StaticClass(), "GetAllWidgetsOfClass",
        {{"WidgetClass", Mod.CardClass}, {"TopLevelOnly", "false"}});
    auto* Scan = G.Out->GetOwningNode();
    Wire(Hide, Port(Scan, K2::PN_Execute));
    Pin Cards = Port(Scan, "FoundWidgets", EGPD_Output);
    G.Set("CardScanIndex", 0);
    Pin Index = G.Get("CardScanIndex");
    Pin Done = G.Branch(G.Op("Less_IntInt", Index, G.ArrayLength(Cards)));
    Pin Loop = Port(G.Out->GetOwningNode(), K2::PN_Execute);
    G.Set("ReportCard", G.CastTo(Mod.CardClass, G.ArrayAt(Cards, Index)));
    G.Invoke("UpdateReportCard");
    G.Set("CardScanIndex", G.Op("Add_IntInt", Index, 1));
    Wire(G.Out, Loop);
    G.Resume(Done);
    G.ArrayClear(Cards);
    G.Set("ReportCard", "None");
    G.Set("CardExtra", "None");
    return G.Compile();
}
}
