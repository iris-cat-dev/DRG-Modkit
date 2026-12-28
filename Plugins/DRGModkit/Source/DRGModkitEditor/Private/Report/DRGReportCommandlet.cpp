#include "Report/DRGReportCommandlet.h"
#include "Report/Report.h"
#include "FindInBlueprintManager.h"
#include "Json.h"
#include "Misc/SecureHash.h"

namespace DRGReport
{
static bool Parse(Recipe& Mod)
{
    if (Mod.Id.IsEmpty() || Mod.Id.Len() > 40 || !FChar::IsAlpha(Mod.Id[0])) return false;
    for (TCHAR Ch : Mod.Id) if (!FChar::IsAlnum(Ch) && Ch != '_') return false;
    FString Source, Kind, Style;
    TSharedPtr<FJsonObject> Object;
    const TArray<TSharedPtr<FJsonValue>>* Rows = nullptr;
    if (!FFileHelper::LoadFileToString(Source, *RecipePath(Mod.Id)) ||
        !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Source), Object) || !Object.IsValid() ||
        !Object->TryGetStringField(TEXT("generator"), Kind) || Kind != TEXT("report") ||
        !Object->TryGetStringField(TEXT("title"), Mod.Title) || Mod.Title.TrimStartAndEnd().IsEmpty() ||
        !Object->TryGetStringField(TEXT("style"), Style) || (Style != TEXT("native") && Style != TEXT("overlay")) ||
        !Object->TryGetArrayField(TEXT("rows"), Rows) || Rows->Num() < 1 || Rows->Num() > (Style == TEXT("native") ? 2 : 8)) return false;
    Mod.Native = Style == TEXT("native");
    Mod.PanelPath = TEXT("/Game/") + Mod.Id + TEXT("/WBP_Report");
    Mod.Fingerprint = FMD5::HashBytes(reinterpret_cast<const uint8*>(*Source), Source.Len() * sizeof(TCHAR));
    TSet<FName> Picked;
    Mod.Rows.Reserve(Rows->Num());
    for (const auto& Item : *Rows)
    {
        const TSharedPtr<FJsonObject>* Data = nullptr;
        FString Member;
        Row& Line = Mod.Rows.AddDefaulted_GetRef();
        if (!Item->TryGetObject(Data) || !(*Data)->TryGetStringField(TEXT("label"), Line.Label) ||
            Line.Label.TrimStartAndEnd().IsEmpty() || !(*Data)->TryGetStringField(TEXT("member"), Member) ||
            !Member.StartsWith(TEXT("Total"))) return false;
        Line.Member = *Member;
        FProperty* Field = FindFProperty<FProperty>(FSD(TEXT("PlayerStatsComponent")), Line.Member);
        if (!Field || Picked.Contains(Line.Member) || !Field->HasAllPropertyFlags(CPF_BlueprintVisible | CPF_Net) ||
            (!Field->IsA<FFloatProperty>() && !Field->IsA<FIntProperty>())) return false;
        Picked.Add(Line.Member);
        Line.Fractional = Field->IsA<FFloatProperty>();
        Line.Values = *(Member + TEXT("Values"));
        Line.Total = *(Member + TEXT("Sum"));
        Line.Body = *(Member + TEXT("Body"));
        Line.Summary = *(Member + TEXT("Summary"));
    }
    return true;
}

static bool Generate(const Recipe& Mod)
{
    const FString Root = TEXT("/Game/") + Mod.Id + TEXT("/");
    for (const TCHAR* Name : {TEXT("InitCave"), TEXT("InitSpacerig"), TEXT("BP_ReportData"), TEXT("DA_ReportData"), TEXT("WBP_Report")})
        if (!CanCreatePackage(Root + Name)) return false;
    UObject* Data = CreateData(Mod);
    if (!Data) return false;
    UClass* Panel = Mod.Native ? NativePanel(Mod) : OverlayPanel(Mod);
    return Panel && BuildEntry(Mod, true, Data, Panel) && BuildEntry(Mod, false, Data, Panel);
}
}

int32 UDRGReportCommandlet::Main(const FString& Params)
{
    using namespace DRGReport;
    Recipe Mod;
    if (!FModuleManager::Get().LoadModule(TEXT("FSD")) || !FParse::Value(*Params, TEXT("ModId="), Mod.Id) || !Parse(Mod))
    {
        UE_LOG(LogTemp, Error, TEXT("Invalid mission report: expected -ModId=ID and replicated PlayerStatsComponent totals"));
        return 1;
    }
    FFindInBlueprintSearchManager::Get();
    const bool Check = FParse::Param(*Params, TEXT("Verify"));
    if (Mod.Native && !NativeDeclaration(Mod, Check)) return 1;
    if (Check ? !Verify(Mod) : !Generate(Mod)) return 1;
    UE_LOG(LogTemp, Display, TEXT("%s %s"), Check ? TEXT("DRG_REPORT_OK") : TEXT("DRG_REPORT_GENERATED"), *Mod.Id);
    return 0;
}
