#include "DRGHub.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintGeneratedClass.h"
#include "Blueprint/WidgetTree.h"
#include "Brushes/SlateColorBrush.h"
#include "Components/Border.h"
#include "Components/Button.h"
#include "Components/CheckBox.h"
#include "Components/ComboBoxString.h"
#include "Components/EditableTextBox.h"
#include "Components/HorizontalBox.h"
#include "Components/HorizontalBoxSlot.h"
#include "Components/InputKeySelector.h"
#include "Components/ScrollBox.h"
#include "Components/Slider.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "K2Node_FunctionResult.h"
#include "Kismet/KismetTextLibrary.h"
#include "Misc/PackageName.h"
#include "WidgetBlueprint.h"

namespace DRGHub
{
using namespace DRGModkit;

static void Layout(UWidgetTree* Tree, const Recipe& Mod)
{
    const FLinearColor Ink(.015f, .022f, .028f), Amber(1.f, .57f, .08f), Paper(.93f, .96f, .97f), Muted(.57f, .65f, .67f);
    auto* Panel = Tree->ConstructWidget<UBorder>();
    Tree->RootWidget = Panel;
    Panel->SetPadding(FMargin(26.f, 20.f));
    Panel->SetBrushColor(Ink);
    auto* Scroll = Tree->ConstructWidget<UScrollBox>();
    Panel->AddChild(Scroll);
    auto* Column = Tree->ConstructWidget<UVerticalBox>();
    Scroll->AddChild(Column);
    auto Text = [Tree](const FString& Value, int32 Size, FLinearColor Color, FName Name = NAME_None)
    {
        auto* Label = Tree->ConstructWidget<UTextBlock>(UTextBlock::StaticClass(), Name);
        Label->SetText(FText::AsCultureInvariant(Value));
        auto Font = Label->Font;
        Font.Size = Size;
        Label->SetFont(Font);
        Label->SetColorAndOpacity(FSlateColor(Color));
        Label->SetAutoWrapText(true);
        Label->bIsVariable = !Name.IsNone();
        return Label;
    };
    Column->AddChildToVerticalBox(Text(Mod.Title, 22, Amber));
    const bool Demo = !Mod.Settings.Num();
    Column->AddChildToVerticalBox(Text(Demo ? TEXT("仅本机生效   /   应用后预览 4 秒") :
        TEXT("仅本机生效   /   应用后写入本地设置"), 12, Muted))->SetPadding(FMargin(0, 4, 0, 18));
    auto Row = [&](const TCHAR* Title, UWidget* Control)
    {
        Control->bIsVariable = true;
        auto* Line = Tree->ConstructWidget<UHorizontalBox>();
        Column->AddChildToVerticalBox(Line)->SetPadding(FMargin(0, 9));
        auto* Left = Line->AddChildToHorizontalBox(Text(Title, 15, Paper));
        Left->SetVerticalAlignment(VAlign_Center);
        Left->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
        auto* Right = Line->AddChildToHorizontalBox(Control);
        Right->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
        Right->SetVerticalAlignment(VAlign_Center);
    };
    // Solid states and a live label: stock editor checkmark textures may not exist in retail.
    auto Toggle = [&](FName Name, FName Display)
    {
        auto* Show = Tree->ConstructWidget<UCheckBox>(UCheckBox::StaticClass(), Name);
        Show->WidgetStyle.SetCheckBoxType(ESlateCheckBoxType::ToggleButton)
            .SetCheckedImage(FSlateColorBrush(Amber)).SetCheckedHoveredImage(FSlateColorBrush(Paper))
            .SetCheckedPressedImage(FSlateColorBrush(Muted)).SetUncheckedImage(FSlateColorBrush(Muted))
            .SetUncheckedHoveredImage(FSlateColorBrush(Paper)).SetUncheckedPressedImage(FSlateColorBrush(Amber))
            .SetPadding(FMargin(12, 5));
        Show->HorizontalAlignment = HAlign_Center;
        Show->AddChild(Text(TEXT("已开启"), 14, Ink, Display));
        return Show;
    };
    auto Menu = [&](FName Name)
    {
        auto* Choices = Tree->ConstructWidget<UComboBoxString>(UComboBoxString::StaticClass(), Name);
        Choices->Font.Size = 14;
        Choices->HasDownArrow = false;
        return Choices;
    };
    if (Demo)
    {
        Row(TEXT("显示问候"), Toggle("ShowBox", "ShowState"));
        auto* Slider = Tree->ConstructWidget<USlider>(USlider::StaticClass(), "AlphaSlider");
        Slider->SetMinValue(.25f);
        Slider->SetSliderHandleColor(Amber);
        Row(TEXT("不透明度   25–100%"), Slider);
        Row(TEXT("文字颜色   /   点选"), Menu("ColorMenu"));
        auto* Key = Tree->ConstructWidget<UInputKeySelector>(UInputKeySelector::StaticClass(), "ReplayKey");
        Key->TextStyle.Font.Size = 14;
        Key->SetAllowModifierKeys(false);
        Key->SetAllowGamepadKeys(false);
        Key->SetNoKeySpecifiedText(FText::AsCultureInvariant(TEXT("未绑定")));
        Key->SetKeySelectionText(FText::AsCultureInvariant(TEXT("请按一个键")));
        Row(TEXT("再次显示   /   单键"), Key);
    }
    for (const Setting& Item : Mod.Settings)
    {
        switch (Item.Kind)
        {
        case SettingKind::Toggle:
            Row(*Item.Label, Toggle(Item.Input, Item.Display));
            break;
        case SettingKind::Number:
        {
            auto* Range = Tree->ConstructWidget<UVerticalBox>();
            auto* Slider = Tree->ConstructWidget<USlider>(USlider::StaticClass(), Item.Input);
            Slider->bIsVariable = true;
            Slider->SetMinValue(Item.Minimum);
            Slider->SetMaxValue(Item.Maximum);
            Slider->SetStepSize((Item.Maximum - Item.Minimum) / 100.f);
            Slider->SetSliderHandleColor(Amber);
            Range->AddChildToVerticalBox(Text(TEXT(""), 13, Amber, Item.Display));
            Range->AddChildToVerticalBox(Slider);
            Row(*FString::Printf(TEXT("%s   [%g, %g]"), *Item.Label, Item.Minimum, Item.Maximum), Range);
            break;
        }
        case SettingKind::Text:
            Row(*Item.Label, Tree->ConstructWidget<UEditableTextBox>(UEditableTextBox::StaticClass(), Item.Input));
            break;
        case SettingKind::Choice:
            Row(*Item.Label, Menu(Item.Input));
            break;
        }
    }
    auto* Actions = Tree->ConstructWidget<UHorizontalBox>();
    Column->AddChildToVerticalBox(Actions)->SetPadding(FMargin(0, 22, 0, 10));
    auto Button = [&](FName Name, const TCHAR* Label, FLinearColor Color)
    {
        auto* B = Tree->ConstructWidget<UButton>(UButton::StaticClass(), Name);
        B->bIsVariable = true;
        B->SetBackgroundColor(Color);
        B->AddChild(Text(Label, 14, Ink));
        auto* Slot = Actions->AddChildToHorizontalBox(B);
        Slot->SetPadding(FMargin(0, 0, 10, 0));
        Slot->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
    };
    Button("SaveButton", TEXT("应用并保存"), Amber);
    Button("ResetButton", TEXT("恢复默认并保存"), Muted);
    Column->AddChildToVerticalBox(Text(Demo ? TEXT("快捷键可留空，避免与游戏按键冲突。") :
        TEXT("恢复默认会立即保存。"), 12, Muted, "Feedback"));
}

static void Status(Flow& G, const TCHAR* Label)
{
    G.Method(G.Get("Feedback"), "SetText");
    GetDefault<K2>()->TrySetDefaultText(*Port(G.Out->GetOwningNode(), "InText"), FText::AsCultureInvariant(Label));
}

static void SwitchLabel(Flow& G, FName Input, FName Display)
{
    Pin Value = G.Call(Math::StaticClass(), "SelectString", {{"A", TEXT("已开启")}, {"B", TEXT("已关闭")},
        {"bPickA", G.Method(G.Get(Input), "IsChecked")}});
    G.Method(G.Get(Display), "SetText", {{"InText", G.Call(UKismetTextLibrary::StaticClass(),
        "Conv_StringToText", {{"InString", Value}})}});
}

static void SliderLabel(Flow& G, const Setting& Item)
{
    Pin Value = G.Call(UKismetTextLibrary::StaticClass(), "Conv_FloatToText",
        {{"Value", G.Method(G.Get(Item.Input), "GetValue")}, {"MaximumFractionalDigits", 6}});
    G.Method(G.Get(Item.Display), "SetText", {{"InText", Value}});
}

static void ReadSettingControl(Flow& G, const Setting& Item, Pin State)
{
    Pin Input = G.Get(Item.Input);
    Pin Data = ReadField(G, State, Item.Field);
    switch (Item.Kind)
    {
    case SettingKind::Toggle:
        G.Method(Input, "SetIsChecked", {{"InIsChecked", Data}});
        SwitchLabel(G, Item.Input, Item.Display);
        break;
    case SettingKind::Number:
        G.Method(Input, "SetValue", {{"InValue", Data}});
        SliderLabel(G, Item);
        break;
    case SettingKind::Text:
        G.Method(Input, "SetText", {{"InText", G.Call(UKismetTextLibrary::StaticClass(), "Conv_StringToText", {{"InString", Data}})}});
        break;
    case SettingKind::Choice:
        G.Method(Input, "SetSelectedOption", {{"Option", Data}});
        break;
    }
}

static Pin DraftValue(Flow& G, const Setting& Item)
{
    Pin Input = G.Get(Item.Input);
    if (Item.Kind == SettingKind::Toggle) return G.Method(Input, "IsChecked");
    if (Item.Kind == SettingKind::Text)
        return G.Call(UKismetTextLibrary::StaticClass(), "Conv_TextToString", {{"InText", G.Method(Input, "GetText")}});
    return Constrain(G, Item, G.Method(Input, Item.Kind == SettingKind::Number ? "GetValue" : "GetSelectedOption"));
}

static bool Controls(Flow& G, UClass* Entry, const Recipe& Mod)
{
    G.Obj("LocalEntry", Entry);
    if (!G.Compile()) return false;
    const bool Demo = !Mod.Settings.Num();
    if (Demo)
    {
        G.CustomEvent("UpdateSwitch");
        SwitchLabel(G, "ShowBox", "ShowState");
        if (!G.Compile()) return false;
    }
    G.CustomEvent("ReadPreferences");
    Pin State = ReadField(G, G.Get("LocalEntry"), "Preferences");
    UClass* Settings = CastChecked<UClass>(State->PinType.PinSubCategoryObject.Get());
    if (Demo)
    {
        G.Method(G.Get("ShowBox"), "SetIsChecked", {{"InIsChecked", ReadField(G, State, "ShowGreeting")}});
        G.Invoke("UpdateSwitch");
        G.Method(G.Get("AlphaSlider"), "SetValue", {{"InValue", ReadField(G, State, "Alpha")}});
        G.Method(G.Get("ColorMenu"), "SetSelectedIndex", {{"Index", ReadField(G, State, "Palette")}});
        G.Method(G.Get("ReplayKey"), "SetSelectedKey", {{"InSelectedKey", ReadField(G, State, "ReplayChord")}});
    }
    for (const Setting& Item : Mod.Settings) ReadSettingControl(G, Item, State);
    if (!G.Compile()) return false;
    // OnInitialized is once per instance. Construct can run every time the host reparents a page.
    G.Event("OnInitialized");
    G.Set("LocalEntry", G.CastTo(Entry, G.Call(Game::StaticClass(), "GetActorOfClass", {{"ActorClass", Entry}})));
    G.Branch(G.Valid(G.Get("LocalEntry")));
    if (Demo)
    {
        for (const TCHAR* Color : {TEXT("琥珀"), TEXT("薄荷"), TEXT("珊瑚")})
            G.Method(G.Get("ColorMenu"), "AddOption", {{"Option", Color}});
    }
    for (const Setting& Item : Mod.Settings)
        for (const FString& Option : Item.Options)
            G.Method(G.Get(Item.Input), "AddOption", {{"Option", Option}});
    G.Invoke("ReadPreferences");
    auto* Apply = G.Bind(G.Get("SaveButton"), UButton::StaticClass(), "OnClicked", TEXT("CommitPreferences"));
    auto* Reset = G.Bind(G.Get("ResetButton"), UButton::StaticClass(), "OnClicked", TEXT("ResetPreferences"));
    if (Demo)
    {
        auto* Changed = G.Bind(G.Get("ShowBox"), UCheckBox::StaticClass(), "OnCheckStateChanged", TEXT("ToggleGreeting"));
        G.Resume(Port(Changed, K2::PN_Then, EGPD_Output));
        G.Invoke("UpdateSwitch");
    }
    else
    {
        auto* Changed = G.Bind(G.Get("LocalEntry"), Entry, "OnSettingsChanged", TEXT("RefreshSettings"));
        for (const Setting& Item : Mod.Settings)
        {
            const bool Toggle = Item.Kind == SettingKind::Toggle;
            if (!Toggle && Item.Kind != SettingKind::Number) continue;
            auto* Edited = G.Bind(G.Get(Item.Input), Toggle ? UCheckBox::StaticClass() : USlider::StaticClass(),
                Toggle ? "OnCheckStateChanged" : "OnValueChanged", TEXT("Preview_") + Item.Key);
            Pin Next = G.Out;
            G.Resume(Port(Edited, K2::PN_Then, EGPD_Output));
            if (Toggle) SwitchLabel(G, Item.Input, Item.Display);
            else SliderLabel(G, Item);
            G.Resume(Next);
        }
        G.Resume(Port(Changed, K2::PN_Then, EGPD_Output));
        G.Invoke("ReadPreferences");
    }

    // Only publish a fresh object to the running mod after a successful disk write.
    for (auto* Event : {Apply, Reset})
    {
        G.Resume(Port(Event, K2::PN_Then, EGPD_Output));
        Pin Owner = G.Get("LocalEntry");
        G.Branch(G.Valid(Owner));
        Pin Draft = G.CastTo(Settings, G.Call(Game::StaticClass(), "CreateSaveGameObject", {{"SaveGameClass", Settings}}));
        if (Event == Apply && Demo)
        {
            WriteField(G, Draft, "ShowGreeting", G.Method(G.Get("ShowBox"), "IsChecked"));
            WriteField(G, Draft, "Alpha", G.Method(G.Get("AlphaSlider"), "GetValue"));
            WriteField(G, Draft, "Palette", G.Method(G.Get("ColorMenu"), "GetSelectedIndex"));
            WriteField(G, Draft, "ReplayChord", ReadField(G, G.Get("ReplayKey"), "SelectedKey"));
        }
        if (Event == Apply)
            for (const Setting& Item : Mod.Settings) WriteField(G, Draft, Item.Field, DraftValue(G, Item));
        Pin Failed = G.Branch(G.Call(Game::StaticClass(), "SaveGameToSlot", {{"SaveGameObject", Draft},
            {"SlotName", ReadField(G, Owner, "PreferenceSlot")}, {"UserIndex", 0}}));
        WriteField(G, Owner, "Preferences", Draft);
        G.Method(Owner, "ApplyPreferences");
        if (Demo) G.Invoke("ReadPreferences");
        Status(G, Event == Apply ? TEXT("设置已保存。") : TEXT("已恢复并保存默认设置。"));
        G.Resume(Failed);
        Status(G, TEXT("保存失败，当前设置未改变。请检查存档目录。"));
    }
    return G.Finish();
}

UClass* BuildPage(const Recipe& Mod, UClass* Entry, UClass* Interface)
{
    const FString Path = Mod.Root + TEXT("WBP_HubSettings");
    if (!CanCreatePackage(Path)) return nullptr;
    auto* BP = Cast<UWidgetBlueprint>(FKismetEditorUtilities::CreateBlueprint(
        UUserWidget::StaticClass(), CreatePackage(*Path), *FPackageName::GetLongPackageAssetName(Path),
        BPTYPE_Normal, UWidgetBlueprint::StaticClass(), UWidgetBlueprintGeneratedClass::StaticClass()));
    if (!BP || !BP->WidgetTree) return nullptr;
    Flow G(BP);
    while (G.Graph->Nodes.Num()) G.Graph->Nodes.Last()->DestroyNode();
    Layout(BP->WidgetTree, Mod);
    if (!FBlueprintEditorUtils::ImplementNewInterface(BP, Interface->GetFName())) return nullptr;
    ResultText(Implementation(BP, "GetPageInfo"), "PageName", Mod.Settings.Num() ? Mod.Title : TEXT("问候设置"));
    TArray<UK2Node_FunctionResult*> Results;
    Implementation(BP, "GetContainerMode")->GetNodesOfClass(Results);
    Value("true").Apply(Port(Results[0], "bStretchToContainer"));
    return Controls(G, Entry, Mod) ? BP->GeneratedClass : nullptr;
}
}
