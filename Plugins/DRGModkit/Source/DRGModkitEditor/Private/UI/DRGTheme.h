#pragma once

#include "CoreMinimal.h"

namespace DRGUI
{
// Slate colors are linear. Solid fills keep the panel independent of editor textures.
struct Theme
{
    FLinearColor Surface = FLinearColor(.009f, .015f, .020f, .97f);
    FLinearColor Tile = FLinearColor(.040f, .058f, .066f);
    FLinearColor Band = FLinearColor(.024f, .036f, .043f);
    FLinearColor Accent = FLinearColor(1.f, .59f, .055f);
    FLinearColor Pressed = FLinearColor(.95f, .33f, .025f);
    FLinearColor Paper = FLinearColor(1.f, .95f, .83f);
    FLinearColor Ink = FLinearColor(.009f, .015f, .020f);
    int32 TitleSize = 23;
    int32 ValueSize = 25;
    int32 BodySize = 16;
    int32 CaptionSize = 14;
};
}
