#pragma once

#include "Common/DRGGraph.h"
#include "Internationalization/PolyglotTextData.h"

namespace DRGLocale
{
struct Recipe
{
    TArray<FString> Cultures;
    TArray<FPolyglotTextData> Rows;
    FString PreviewPath;
};

TArray<FPolyglotTextData>* Table(UObject* Object);
bool Verify(const FString& Path, const Recipe& Mod);
}
