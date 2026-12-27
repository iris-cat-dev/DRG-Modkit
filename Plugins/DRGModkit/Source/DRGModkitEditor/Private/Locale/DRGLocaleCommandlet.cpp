#include "DRGLocaleCommandlet.h"
#include "DRGLocale.h"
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
#include "FindInBlueprintManager.h"
#include "Kismet/KismetTextLibrary.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/Paths.h"
#include "Serialization/JsonSerializer.h"
#include "WidgetBlueprint.h"

DEFINE_LOG_CATEGORY_STATIC(LogDRGLocale, Log, All);

namespace DRGLocale
{
using namespace DRGModkit;

static bool ReadRecipe(const FString& Id, Recipe& Mod)
{
    if (Id.IsEmpty() || Id.Len() > 40 || !FChar::IsAlpha(Id[0])) return false;
    for (TCHAR C : Id) if (!FChar::IsAlnum(C) && C != '_') return false;
    FString Source;
    if (!FFileHelper::LoadFileToString(Source, *(FPaths::ProjectDir() / TEXT("Mods") / (Id + TEXT(".json"))))) return false;
    auto Reader = TJsonReaderFactory<>::Create(Source);
    TSharedPtr<FJsonObject> Json;
    FString Namespace, Preview;
    using Array = TArray<TSharedPtr<FJsonValue>>;
    const Array* Rows = nullptr;
    if (!FJsonSerializer::Deserialize(Reader, Json) || !Json.IsValid() ||
        !Json->TryGetStringField(TEXT("namespace"), Namespace) || Namespace.IsEmpty() ||
        !Json->TryGetStringArrayField(TEXT("cultures"), Mod.Cultures) || !Mod.Cultures.Num() || Mod.Cultures[0] != TEXT("en") ||
        !Json->TryGetArrayField(TEXT("rows"), Rows) || !Rows->Num()) return false;
    Json->TryGetStringField(TEXT("preview_key"), Preview);
    int32 PreviewIndex = INDEX_NONE;
    Mod.Rows.Reserve(Rows->Num());
    for (const auto& Value : *Rows)
    {
        const Array* Fields = nullptr;
        if (!Value->TryGetArray(Fields) || Fields->Num() != Mod.Cultures.Num() + 1) return false;
        FString Key, Native;
        if (!(*Fields)[0]->TryGetString(Key) || Key.IsEmpty() || !(*Fields)[1]->TryGetString(Native) || Native.IsEmpty()) return false;
        if (Key.Equals(Preview, ESearchCase::CaseSensitive)) PreviewIndex = Mod.Rows.Num();
        auto& Row = Mod.Rows.Emplace_GetRef(ELocalizedTextSourceCategory::Game, Namespace, Key, Native, TEXT("en"));
        for (int32 I = 1; I < Mod.Cultures.Num(); ++I)
        {
            FString Text;
            if (Mod.Cultures[I].IsEmpty() || !(*Fields)[I + 1]->TryGetString(Text)) return false;
            if (!Text.IsEmpty()) Row.AddLocalizedString(Mod.Cultures[I], Text);
        }
    }
    if (!Preview.IsEmpty())
    {
        if (PreviewIndex == INDEX_NONE) return false;
        // Leave the chosen FText in the loop's result field; don't register it a second time.
        Mod.Rows.Swap(PreviewIndex, Mod.Rows.Num() - 1);
        Mod.PreviewPath = TEXT("/Game/") + Id + TEXT("/WBP_Locale");
    }
    return true;
}

TArray<FPolyglotTextData>* Table(UObject* Object)
{
    auto* Array = FindFProperty<FArrayProperty>(Object->GetClass(), "LocaleRows");
    auto* Inner = Array ? CastField<FStructProperty>(Array->Inner) : nullptr;
    if (!Inner || Inner->Struct != TBaseStructure<FPolyglotTextData>::Get()) return nullptr;
    return Array->ContainerPtrToValuePtr<TArray<FPolyglotTextData>>(Object);
}

static UClass* BuildPreview(const FString& Path)
{
    auto* BP = Cast<UWidgetBlueprint>(FKismetEditorUtilities::CreateBlueprint(
        UUserWidget::StaticClass(), CreatePackage(*Path), *FPackageName::GetLongPackageAssetName(Path),
        BPTYPE_Normal, UWidgetBlueprint::StaticClass(), UWidgetBlueprintGeneratedClass::StaticClass()));
    if (!BP || !BP->WidgetTree) return nullptr;
    auto* Tree = BP->WidgetTree;
    auto* Canvas = Tree->ConstructWidget<UCanvasPanel>();
    Tree->RootWidget = Canvas;
    Canvas->SetVisibility(ESlateVisibility::HitTestInvisible);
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
    auto* Label = Tree->ConstructWidget<UTextBlock>(UTextBlock::StaticClass(), TEXT("LocaleCaption"));
    Label->bIsVariable = true;
    Label->SetJustification(ETextJustify::Center);
    Panel->AddChild(Label);
    if (!CompileBlueprint(BP)) return nullptr;
    auto* Defaults = BP->GeneratedClass->GetDefaultObject<UUserWidget>();
    Defaults->bIsFocusable = false;
    Defaults->SetVisibility(ESlateVisibility::HitTestInvisible);
    return Save(BP) ? BP->GeneratedClass : nullptr;
}

static void ShowPreview(Flow& G, UClass* Panel)
{
    G.Sys("Delay", {{"Duration", .25f}});
    Pin Retry = Port(G.Out->GetOwningNode(), K2::PN_Execute);
    Pin PC = G.Call(Game::StaticClass(), "GetPlayerController", {{"PlayerIndex", 0}});
    Wire(G.Branch(G.Valid(PC)), Retry);
    Wire(G.Branch(G.Method(PC, "IsLocalController")), Retry);
    Pin Created = G.Call(UWidgetBlueprintLibrary::StaticClass(), "Create", {{"WidgetType", Panel}, {"OwningPlayer", PC}});
    G.Branch(G.Valid(Created));
    G.Set("LocalePanel", G.CastTo(Panel, Created));
    G.Method(DRGHub::ReadField(G, G.Get("LocalePanel"), "LocaleCaption"), "SetText", {{"InText", G.Get("RegisteredText")}});
    G.Method(G.Get("LocalePanel"), "AddToViewport", {{"ZOrder", 10}});
    G.Sys("Delay", {{"Duration", 8.f}});
    Pin Timeout = G.Out;
    G.Event("ReceiveEndPlay");
    G.Branch(G.Valid(G.Get("LocalePanel")));
    Wire(Timeout, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    G.Method(G.Get("LocalePanel"), "RemoveFromParent");
    G.Set("LocalePanel", "None");
}

static bool BuildEntry(const FString& Path, UClass* Panel, TArray<FPolyglotTextData> Rows)
{
    Flow G(Path);
    FEdGraphPinType Type;
    Type.PinCategory = K2::PC_Struct;
    Type.PinSubCategoryObject = TBaseStructure<FPolyglotTextData>::Get();
    Type.ContainerType = EPinContainerType::Array;
    if (!FBlueprintEditorUtils::AddMemberVariable(G.BP, "LocaleRows", Type)) return false;
    G.Field("LocaleIndex", K2::PC_Int);
    G.Field("RegisteredText", K2::PC_Text);
    if (Panel) G.Obj("LocalePanel", Panel);
    if (!G.Compile()) return false;
    G.Event("ReceiveBeginPlay");
    G.Branch(G.Not(G.Sys("IsDedicatedServer")));
    G.Set("LocaleIndex", 0);
    Pin Done = G.Branch(G.Op("Less_IntInt", G.Get("LocaleIndex"), G.ArrayLength(G.Get("LocaleRows"))));
    Pin Loop = Port(G.Out->GetOwningNode(), K2::PN_Execute);
    Pin Row = G.ArrayAt(G.Get("LocaleRows"), G.Get("LocaleIndex"));
    G.Set("RegisteredText", G.Call(UKismetTextLibrary::StaticClass(), "PolyglotDataToText", {{"PolyglotData", Row}}));
    G.Set("LocaleIndex", G.Op("Add_IntInt", G.Get("LocaleIndex"), 1));
    Wire(G.Out, Loop);
    if (Panel)
    {
        G.Resume(Done);
        ShowPreview(G, Panel);
    }
    if (!G.Compile()) return false;
    auto* Defaults = Table(G.BP->GeneratedClass->GetDefaultObject());
    if (!Defaults) return false;
    *Defaults = MoveTemp(Rows);
    return Save(G.BP);
}
}

int32 UDRGLocaleCommandlet::Main(const FString& Params)
{
    using namespace DRGLocale;
    FString Id;
    Recipe Mod;
    if (!FParse::Value(*Params, TEXT("ModId="), Id) || !ReadRecipe(Id, Mod))
    {
        UE_LOG(LogDRGLocale, Error, TEXT("Expected -ModId=<id> and a valid locale recipe"));
        return 1;
    }
    const FString Root = TEXT("/Game/") + Id + TEXT("/");
    const FString Cave = Root + TEXT("InitCave"), Rig = Root + TEXT("InitSpacerig");
    FFindInBlueprintSearchManager::Get();
    if (FParse::Param(*Params, TEXT("Verify")))
    {
        if (!Verify(Cave, Mod) || !Verify(Rig, Mod)) return 1;
        UE_LOG(LogDRGLocale, Display, TEXT("DRG_LOCALE_OK %s: %d rows, %d cultures"), *Id, Mod.Rows.Num(), Mod.Cultures.Num());
        return 0;
    }
    if (!CanCreatePackage(Cave) || !CanCreatePackage(Rig)) return 1;
    UClass* Panel = nullptr;
    if (!Mod.PreviewPath.IsEmpty())
    {
        if (!CanCreatePackage(Mod.PreviewPath)) return 1;
        Panel = BuildPreview(Mod.PreviewPath);
        if (!Panel) return 1;
    }
    if (!BuildEntry(Cave, Panel, Mod.Rows) || !BuildEntry(Rig, Panel, MoveTemp(Mod.Rows))) return 1;
    UE_LOG(LogDRGLocale, Display, TEXT("DRG_LOCALE_GENERATED %s"), *Id);
    return 0;
}
