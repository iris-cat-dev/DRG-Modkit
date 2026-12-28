#pragma once

#include "Common/DRGGraph.h"

class UUserWidget;

namespace DRGReport
{
using namespace DRGModkit;

// A row selects one replicated statistic. Values and PlayerIds use the same indices.
struct Row
{
    FString Label;
    FName Member;
    bool Fractional;
    FName Values, Total, Body, Summary;
};

struct Recipe
{
    FString Id, Title, Fingerprint, PanelPath;
    bool Native;
    TArray<Row> Rows;
    UClass* CardClass = nullptr;
};

bool NativeDeclaration(Recipe& Mod, bool Verify);
UClass* NativePanel(const Recipe& Mod);
UClass* OverlayPanel(const Recipe& Mod);
bool NativeGraph(const Recipe& Mod, Flow& G, UClass* Panel);
bool OverlayGraph(const Recipe& Mod, Flow& G, UClass* Panel);
UObject* CreateData(const Recipe& Mod);
bool CaptureGraph(const Recipe& Mod, Flow& G);
bool BuildEntry(const Recipe& Mod, bool Cave, UObject* Data, UClass* Panel);
int32 FixtureValue(FName Member, int32 Sample);
bool CheckNative(const Recipe& Mod, UWorld* World, APlayerController* PC, AActor* Entry);
bool CheckOverlay(const Recipe& Mod, UWorld* World, APlayerController* PC, AActor* Entry);
bool Preview(const Recipe& Mod, UUserWidget* Panel);
bool Verify(const Recipe& Mod);
}
