#pragma once

#include "UI/DRGTheme.h"
#include "Layout/Margin.h"
#include "Types/SlateEnums.h"
#include "Widgets/Layout/Anchors.h"

class UBorder;
class UButton;
class UHorizontalBox;
class UScaleBox;
class UTextBlock;
class UVerticalBox;
class UWidget;
class UWidgetBlueprint;
class UWidgetTree;

namespace DRGUI
{
// New /Game/ package, empty event graph. The caller compiles and saves it.
UWidgetBlueprint* CreateWidgetBlueprint(const FString& Path, UClass* Parent = nullptr);

// One side panel per widget. Only the contents of Details scroll.
struct SidePanel
{
    UVerticalBox* Fixed;
    UVerticalBox* Details;
    static const FName Card, Collapse, Expand, Scroll;
};

struct WidgetBuilder
{
    explicit WidgetBuilder(UWidgetTree* Tree, const Theme& Style = Theme());

    // Named children are exposed to the generated Blueprint graph.
    UTextBlock* Text(const FString& Caption, int32 Size, FLinearColor Color, FName Name = NAME_None);
    UBorder* Frame(FLinearColor Color, FMargin Padding, FName Name = NAME_None);
    UScaleBox* Fit(UWidget* Content, EHorizontalAlignment Align = HAlign_Center);
    UButton* Button(FName Name, const FString& Caption);

    SidePanel Panel(const FAnchors& Area, const FString& Title, const FString& FoldLabel, const FString& TabLabel);
    UHorizontalBox* SummaryLine(UVerticalBox* Fixed);
    void Metric(UHorizontalBox* Line, const FString& Caption, FName ValueName);
    bool Section(UVerticalBox* Details, const FString& Heading, FName BodyName);

private:
    UWidgetTree* Tree;
    Theme Style;
};

// Binds the fold controls on Construct, releases them on Destruct and sets non-modal defaults.
bool CompileSidePanel(UWidgetBlueprint* BP);
}
