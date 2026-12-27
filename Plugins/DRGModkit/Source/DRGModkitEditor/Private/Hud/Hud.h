#pragma once

#include "Common/DRGGraph.h"
#include "Widgets/Layout/Anchors.h"

class UWidgetBlueprint;

namespace DRGHud
{
struct Row
{
    FString Label;
    UClass* Target = nullptr;
    FName Member;
    FProperty* Scalar = nullptr;
    bool Getter = false;
    FName Source, Present, Reading, Line, Caption, ValueBlock;
};

struct Recipe
{
    FString Id, EntryPath, PanelPath, Title, Fingerprint;
    bool Native = false, Right = false;
    float Scale = 1.f, Avoid = .32f;
    TArray<Row> Rows;
    UClass* MainClass = nullptr;
    UObject* Group = nullptr;

    // Keep the center and bottom clear even when an oversized title or eight rows need shrinking.
    FAnchors Area() const { return FAnchors(Right ? .66f : .025f, Avoid, Right ? .975f : .34f, .73f); }
};

constexpr float Period = .25f;
bool Declarations(Recipe& Mod, bool VerifyOnly);
UWidgetBlueprint* MakePanel(const Recipe& Mod);
bool Generate(const Recipe& Mod);
bool Verify(const Recipe& Mod);
}
