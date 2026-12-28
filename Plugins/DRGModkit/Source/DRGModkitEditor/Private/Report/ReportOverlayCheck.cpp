#include "Report/Report.h"
#include "Common/DRGChecks.h"
#include "UI/DRGWidgetBuilder.h"
#include "Blueprint/UserWidget.h"
#include "Components/Button.h"
#include "Components/ScrollBox.h"
#include "Components/TextBlock.h"
#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "Layout/ArrangedChildren.h"
#include "Misc/ScopeExit.h"
#include "Widgets/SWidget.h"

namespace DRGReport
{
namespace OverlayCheck
{
static bool Fail(const TCHAR* Reason)
{
    UE_LOG(LogTemp, Error, TEXT("Report overlay check: %s"), Reason);
    return false;
}

template<class T> static TArray<T>& Column(UObject* Data, FName Name)
{
    return *FindFieldChecked<FArrayProperty>(Data->GetClass(), Name)->ContainerPtrToValuePtr<TArray<T>>(Data);
}

static bool Matches(const Recipe& Mod, UUserWidget* Panel, UObject* Data)
{
    const auto& Ids = Column<int32>(Data, "PlayerIds");
    const auto& Names = Column<FString>(Data, "PlayerNames");
    if (Ids.Num() == 0 || Ids.Num() != Names.Num()) return false;
    for (const Row& Metric : Mod.Rows)
    {
        auto* Body = Cast<UTextBlock>(Panel->GetWidgetFromName(Metric.Body));
        auto* Summary = Cast<UTextBlock>(Panel->GetWidgetFromName(Metric.Summary));
        const auto& Values = Column<float>(Data, Metric.Values);
        if (!Body || !Summary || !Body->IsVisible() || !Summary->IsVisible() || Values.Num() != Ids.Num()) return false;
        auto Number = [&](float Value) {
            return Metric.Fractional ? FString::SanitizeFloat(Value) : FString::FromInt(FMath::RoundToInt(Value));
        };
        TArray<FString> Lines;
        Body->GetText().ToString().ParseIntoArrayLines(Lines, false);
        if (Lines.Num() != Ids.Num()) return false;
        float Total = 0.f;
        for (int32 Index = 0; Index < Ids.Num(); ++Index)
        {
            const FString Expected = FString::Printf(TEXT("%s  #%d    /    %s"), *Names[Index], Ids[Index], *Number(Values[Index]));
            if (Lines[Index] != Expected) return false;
            Total += Values[Index];
        }
        if (Summary->GetText().ToString() != Number(Total)) return false;
    }
    return true;
}

// A separate instance exercises a live refresh without editing the captured session or an asset.
static UObject* LongList(const Recipe& Mod, UClass* Type)
{
    auto* Data = NewObject<UObject>(GetTransientPackage(), Type, NAME_None, RF_Transient);
    constexpr int32 Count = 48;
    auto& Ids = Column<int32>(Data, "PlayerIds");
    auto& Names = Column<FString>(Data, "PlayerNames");
    Ids.Reserve(Count);
    Names.Reserve(Count);
    for (int32 I = 0; I < Count; ++I)
    {
        Ids.Add(200 - I);
        Names.Add(TEXT("Miner"));
    }
    for (int32 M = 0; M < Mod.Rows.Num(); ++M)
    {
        const Row& Metric = Mod.Rows[M];
        auto& Values = Column<float>(Data, Metric.Values);
        Values.Reserve(Count);
        float Total = 0.f;
        for (int32 I = 0; I < Count; ++I)
        {
            const float Value = float(I + M) + (Metric.Fractional ? .25f : 0.f);
            Values.Add(Value);
            Total += Value;
        }
        FindFieldChecked<FFloatProperty>(Type, Metric.Total)->SetPropertyValue_InContainer(Data, Total);
    }
    return Data;
}

// Slate's cached geometry is not populated without a frame. Arrange the actual tree even on NullRHI.
static TOptional<FGeometry> FindGeometry(const TSharedRef<SWidget>& Root, const FGeometry& Area, const TSharedPtr<SWidget>& Target)
{
    if (Root == Target) return Area;
    FArrangedChildren Children(EVisibility::Visible);
    Root->ArrangeChildren(Area, Children);
    for (const auto& Child : Children.GetInternalArray())
    {
        auto Found = FindGeometry(Child.Widget, Child.Geometry, Target);
        if (Found.IsSet()) return Found;
    }
    return {};
}

static bool Scrolls(const Recipe& Mod, UUserWidget* Panel)
{
    auto* Scroll = Cast<UScrollBox>(Panel->GetWidgetFromName(DRGUI::SidePanel::Scroll));
    if (!Scroll || !Scroll->IsVisible()) return false;
    auto Root = DRGChecks::Prepass(Panel);
    const FGeometry Area = FGeometry::MakeRoot(FVector2D(1280, 720), FSlateLayoutTransform());
    auto Box = Scroll->GetCachedWidget();
    auto Body = Panel->GetSlateWidgetFromName(Mod.Rows.Last().Body);
    auto Summary = Panel->GetSlateWidgetFromName(Mod.Rows.Last().Summary);
    if (!Box || !Body || !Summary) return false;
    auto Clip = FindGeometry(Root, Area, Box);
    if (!Clip || Clip->GetLocalSize().Y <= 0.f) return false;
    Box->Tick(*Clip, 0., 0.f);
    auto Before = FindGeometry(Root, Area, Body);
    auto Fixed = FindGeometry(Root, Area, Summary);
    if (!Before || !Fixed || Fixed->GetAbsoluteSize().Y <= 0.f || Scroll->GetScrollOffsetOfEnd() <= 0.f) return false;
    Scroll->ScrollToEnd();
    Box->Tick(*Clip, .016, .016f);
    auto After = FindGeometry(Root, Area, Body);
    auto Pinned = FindGeometry(Root, Area, Summary);
    return After && Pinned && Scroll->GetScrollOffset() > 0.f &&
        After->GetAbsolutePosition().Y < Before->GetAbsolutePosition().Y &&
        Pinned->GetAbsolutePosition().Equals(Fixed->GetAbsolutePosition());
}
}

bool CheckOverlay(const Recipe& Mod, UWorld* World, APlayerController* PC, AActor* Entry)
{
    using namespace OverlayCheck;
    using DRGUI::SidePanel;
    if (!IsValid(Entry) || !IsValid(PC) || PC->GetWorld() != World || !PC->IsLocalController()) return Fail(TEXT("local controller"));
    auto* Owner = FindFProperty<FObjectPropertyBase>(Entry->GetClass(), "LocalOwner");
    auto* Source = FindFProperty<FObjectPropertyBase>(Entry->GetClass(), "ReportData");
    auto* View = FindFProperty<FObjectPropertyBase>(Entry->GetClass(), "ReportOverlay");
    auto* Snapshot = Source ? Source->GetObjectPropertyValue_InContainer(Entry) : nullptr;
    if (!Owner || !View || !Snapshot || View->GetObjectPropertyValue_InContainer(Entry)) return Fail(TEXT("session or stale overlay"));
    auto Mount = [&]() {
        Entry->ProcessEvent(Entry->FindFunctionChecked("MountReport"), nullptr);
        return Cast<UUserWidget>(View->GetObjectPropertyValue_InContainer(Entry));
    };
    Owner->SetObjectPropertyValue_InContainer(Entry, PC);
    auto* Panel = Mount();
    if (!Panel || Panel->GetOwningPlayer() != PC || (World->GetGameViewport() && !Panel->IsInViewport()) || Panel->bIsFocusable ||
        Panel->GetVisibility() != ESlateVisibility::SelfHitTestInvisible) return Fail(TEXT("mount, owner or focus"));
    auto* Card = Panel->GetWidgetFromName(SidePanel::Card);
    auto* Fold = Cast<UButton>(Panel->GetWidgetFromName(SidePanel::Collapse));
    auto* Open = Cast<UButton>(Panel->GetWidgetFromName(SidePanel::Expand));
    if (!Card || !Fold || !Open || Fold->IsFocusable || Open->IsFocusable) return Fail(TEXT("fold controls"));
    {
        // Retain the Slate tree while interacting, then let RemoveFromParent deliver Destruct.
        auto Slate = DRGChecks::Prepass(Panel);
        if (!Card->IsVisible() || Open->IsVisible() || !Matches(Mod, Panel, Snapshot)) return Fail(TEXT("visible player rows and totals"));
        if (!DRGChecks::Click(Panel, SidePanel::Collapse) || Card->IsVisible() || !Open->IsVisible()) return Fail(TEXT("collapse"));
        if (Mount() != Panel || Card->IsVisible() || !Open->IsVisible()) return Fail(TEXT("refresh while folded"));
        if (!DRGChecks::Click(Panel, SidePanel::Expand) || !Card->IsVisible() || Open->IsVisible() ||
            !Matches(Mod, Panel, Snapshot)) return Fail(TEXT("reopen without duplicated rows"));
        if (!Preview(Mod, Panel)) return false;
        auto* Many = LongList(Mod, Snapshot->GetClass());
        Source->SetObjectPropertyValue_InContainer(Entry, Many);
        ON_SCOPE_EXIT { Source->SetObjectPropertyValue_InContainer(Entry, Snapshot); };
        if (Mount() != Panel || !Matches(Mod, Panel, Many)) return Fail(TEXT("long list and fractional values"));
        if (!Scrolls(Mod, Panel)) return Fail(TEXT("scrolling body and fixed summary"));
    }
    Entry->ProcessEvent(Entry->FindFunctionChecked("DismissReport"), nullptr);
    if (View->GetObjectPropertyValue_InContainer(Entry) || Panel->IsInViewport() || Fold->OnClicked.IsBound() || Open->OnClicked.IsBound())
        return Fail(TEXT("viewport or button listeners retained after dismissal"));
    UE_LOG(LogTemp, Display, TEXT("Report overlay: per-player values, totals, fold, reuse, long-list scroll and teardown passed"));
    return true;
}
}
