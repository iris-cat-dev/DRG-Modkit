#pragma once

#include "Common/DRGGraph.h"

class UWidgetBlueprint;

namespace DRGWatch
{
struct Argument
{
    FProperty* Property;
    FName Column;
    FName Category; // None when the parameter is listed but not captured.
};

struct Recipe
{
    FString Id, EntryPath, PanelPath, RecordPath;
    UClass* Target = nullptr;
    FName Member;
    UFunction* Getter = nullptr;
    FProperty* Scalar = nullptr;
    FMulticastDelegateProperty* Event = nullptr;
    TArray<Argument> Arguments;
    FString Signature;
    // Empty for a single watch. A trace namespaces source-local fields in one
    // actor and one SaveGame, with a common clock and global callback ordinal.
    FString Prefix, Alias;

    FName Key(FName Name) const { return Prefix.IsEmpty() ? Name : FName(*(Prefix + Name.ToString())); }

    bool Capture() const { return !RecordPath.IsEmpty(); }
    FString Slot() const { return (Prefix.IsEmpty() ? TEXT("DRGWatch_") : TEXT("DRGTrace_")) + Id; }

    FString Title() const { return Target->GetName() + TEXT(".") + Member.ToString(); }
};

constexpr float Period = .5f;
constexpr int32 Capacity = 256;
constexpr float SavePeriod = 5.f;
void DescribeCapture(Recipe& Mod);
bool RecordColumns(DRGModkit::Flow& Record, const Recipe& Mod);
void SourceMetadata(DRGModkit::Flow& G, const Recipe& Mod);
UBlueprint* BuildRecord(const Recipe& Mod);
void CaptureFields(DRGModkit::Flow& G, const Recipe& Mod, UClass* RecordClass);
void StartCapture(DRGModkit::Flow& G, const Recipe& Mod, UClass* RecordClass);
void CaptureEvent(DRGModkit::Flow& G, const Recipe& Mod, UK2Node_CustomEvent* Callback, DRGModkit::Pin Reading);
void EndCapture(DRGModkit::Flow& G);
UWidgetBlueprint* BuildPanel(const Recipe& Mod);
bool Generate(const Recipe& Mod);
bool Verify(const Recipe& Mod);
bool GenerateTrace(const TArray<Recipe>& Sources);
bool VerifyTrace(const TArray<Recipe>& Sources);
}
