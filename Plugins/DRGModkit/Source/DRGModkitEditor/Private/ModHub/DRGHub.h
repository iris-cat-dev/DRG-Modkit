#pragma once

#include "Common/DRGGraph.h"

class FJsonObject;

namespace DRGHub
{
enum class SettingKind { Toggle, Number, Text, Choice };

struct Setting
{
    SettingKind Kind = SettingKind::Toggle;
    FString Key, Label;
    FName Field, Input, Display;
    bool Checked = false;
    float Minimum = 0.f, Maximum = 0.f, Initial = 0.f;
    FString DefaultText;
    TArray<FString> Options;
};

struct Recipe
{
    FString Root, ActorPath, Slot;
    FString Title, Author, Version;
    TArray<Setting> Settings;
};

bool ReadSettings(const FJsonObject& Config, TArray<Setting>& Out);
bool Generate(const Recipe& Mod, UClass* Greeting);
bool Verify(const Recipe& Mod);

// Only the page and bridge implement third-party interfaces. No hard edge back to them from Init*.
UClass* BuildEntry(const Recipe& Mod, UClass* Greeting);
UClass* BuildPage(const Recipe& Mod, UClass* Entry, UClass* Interface);
DRGModkit::Pin Constrain(DRGModkit::Flow& G, const Setting& Item, DRGModkit::Pin Input);
DRGModkit::Pin ReadField(DRGModkit::Flow& G, DRGModkit::Pin Object, FName Name);
void WriteField(DRGModkit::Flow& G, DRGModkit::Pin Object, FName Name, DRGModkit::Value Data);
UEdGraph* Implementation(UBlueprint* BP, FName Function);
void ResultText(UEdGraph* Graph, FName Output, const FString& Text);
}
