#include "Report/Report.h"
#include "UI/DRGWidgetBuilder.h"
#include "Blueprint/WidgetBlueprintLibrary.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "Kismet/KismetStringLibrary.h"
#include "Kismet/KismetTextLibrary.h"
#include "WidgetBlueprint.h"

namespace DRGReport
{
UClass* OverlayPanel(const Recipe& Mod)
{
    auto* BP = DRGUI::CreateWidgetBlueprint(Mod.PanelPath);
    if (!BP) return nullptr;
    const DRGUI::Theme Style;
    DRGUI::WidgetBuilder UI(BP->WidgetTree, Style);
    auto Page = UI.Panel(FAnchors(.65f, .095f, .985f, .87f), Mod.Title, TEXT("收起  >"), TEXT("<  展开报表"));
    Page.Fixed->AddChildToVerticalBox(UI.Text(TEXT("小队合计"), Style.CaptionSize, Style.Paper))->SetPadding(FMargin(2, 0, 0, 4));
    UHorizontalBox* Line = nullptr;
    for (int32 Index = 0; Index < Mod.Rows.Num(); ++Index)
    {
        const Row& Metric = Mod.Rows[Index];
        if (Index % 4 == 0) Line = UI.SummaryLine(Page.Fixed);
        UI.Metric(Line, Metric.Label, Metric.Summary);
        if (!UI.Section(Page.Details, Metric.Label, Metric.Body)) return nullptr;
    }
    if (!DRGUI::CompileSidePanel(BP) || !Save(BP)) return nullptr;
    return BP->GeneratedClass;
}

namespace Overlay
{
static Pin Number(Flow& G, const Row& Metric, Pin Value)
{
    if (!Metric.Fractional) Value = G.Call(Math::StaticClass(), "Round", {{"A", Value}});
    return G.ToString(Value);
}

static Pin Update(Flow& G, FName Label, Pin Content, Pin AlsoFrom = nullptr)
{
    // Materialize the joined string once; polling unchanged data must not invalidate text layout.
    G.Set("OverlayText", G.ToText(Content));
    if (AlsoFrom) Wire(AlsoFrom, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    Pin Block = G.Read(G.Get("ReportOverlay"), Label);
    Pin Text = G.Get("OverlayText");
    Pin Same = G.Branch(G.Call(UKismetTextLibrary::StaticClass(), "NotEqual_TextText",
        {{"A", G.Method(Block, "GetText")}, {"B", Text}}));
    G.Method(Block, "SetText", {{"InText", Text}});
    return Same;
}

static void Paint(Flow& G, const Recipe& Mod, Pin Reuse)
{
    auto Data = [&](FName Member) { return G.Read(G.Get("ReportData"), Member); };
    G.Set("OverlayIndex", 0);
    Wire(Reuse, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    Pin Index = G.Get("OverlayIndex");
    Pin Ids = Data("PlayerIds");
    Pin End = G.Branch(G.Op("Less_IntInt", Index, G.ArrayLength(Ids)));
    Pin Loop = Port(G.Out->GetOwningNode(), K2::PN_Execute);
    // PlayerIds is the snapshot's key column. All metric arrays share its slots, even for equal names.
    Pin Name = G.ArrayAt(Data("PlayerNames"), Index);
    Pin Identity = G.Concat(G.Concat(Name, TEXT("  #")), G.ToString(G.ArrayAt(Ids, Index)));
    G.Set("OverlayPrefix", G.Concat(Identity, TEXT("    /    ")));
    for (const Row& Metric : Mod.Rows)
    {
        Pin Value = G.ArrayAt(Data(Metric.Values), Index);
        G.ArrayAdd(G.Get(Metric.Member), G.Concat(G.Get("OverlayPrefix"), Number(G, Metric, Value)));
    }
    G.Set("OverlayIndex", G.Op("Add_IntInt", Index, 1));
    Wire(G.Out, Loop);
    G.Resume(End);
    for (const Row& Metric : Mod.Rows)
    {
        Pin Text = G.Call(UKismetStringLibrary::StaticClass(), "JoinStringArray",
            {{"SourceArray", G.Get(Metric.Member)}, {"Separator", TEXT("\n")}});
        Pin SameSummary = Update(G, Metric.Summary, Number(G, Metric, Data(Metric.Total)));
        Pin SameBody = Update(G, Metric.Body, Text, SameSummary);
        G.ArrayClear(G.Get(Metric.Member));
        Wire(SameBody, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    }
}
}

bool OverlayGraph(const Recipe& Mod, Flow& G, UClass* Panel)
{
    G.Obj("ReportOverlay", Panel);
    G.Field("OverlayIndex", K2::PC_Int);
    G.Field("OverlayPrefix", K2::PC_String);
    G.Field("OverlayText", K2::PC_Text);
    // One scratch list per counter, joined and cleared after a single pass over the players.
    for (const Row& Metric : Mod.Rows) G.ArrayField(Metric.Member, K2::PC_String);
    if (!G.Compile()) return false;

    G.CustomEvent("DismissReport");
    Pin Absent = G.Branch(G.Valid(G.Get("ReportOverlay")));
    G.Method(G.Get("ReportOverlay"), "RemoveFromParent");
    G.Set("ReportOverlay", "None");
    Wire(Absent, Port(G.Out->GetOwningNode(), K2::PN_Execute));

    G.CustomEvent("MountReport");
    // The entry's window gate dismisses the old owner before committing LocalOwner.
    Pin Reuse = G.Branch(G.Not(G.Valid(G.Get("ReportOverlay"))));
    Pin Created = G.Call(UWidgetBlueprintLibrary::StaticClass(), "Create",
        {{"WidgetType", Panel}, {"OwningPlayer", G.Get("LocalOwner")}});
    G.Branch(G.Valid(Created));
    G.Set("ReportOverlay", G.CastTo(Panel, Created));
    G.Method(G.Get("ReportOverlay"), "AddToViewport", {{"ZOrder", 200}});
    Overlay::Paint(G, Mod, Reuse);
    return G.Compile();
}
}
