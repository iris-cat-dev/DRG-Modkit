#pragma once

#include "Common/DRGGraph.h"

namespace DRGHub
{
struct Recipe
{
    FString Root, ActorPath, Slot;
    FString Title, Author, Version;
};

bool Generate(const Recipe& Mod, UClass* Greeting);
bool Verify(const Recipe& Mod);

// Only the page and bridge implement third-party interfaces. No hard edge back to them from Init*.
UClass* BuildEntry(const Recipe& Mod, UClass* Greeting);
UClass* BuildPage(const Recipe& Mod, UClass* Entry, UClass* Interface);
DRGModkit::Pin ReadField(DRGModkit::Flow& G, DRGModkit::Pin Object, FName Name);
void WriteField(DRGModkit::Flow& G, DRGModkit::Pin Object, FName Name, DRGModkit::Value Data);
UEdGraph* Implementation(UBlueprint* BP, FName Function);
void ResultText(UEdGraph* Graph, FName Output, const FString& Text);
}
