#pragma once

#include "Common/DRGGraph.h"

namespace DRGSessionData
{
using namespace DRGModkit;

// The registry asset pins only transient data objects, never a GameInstance or its World.
// Each game instance has one pending snapshot. The reader consumes it exactly once.
UObject* Create(const FString& ClassPath, const FString& AssetPath, TFunctionRef<void(Flow&)> DefineValues);
void Declare(Flow& G, UClass* DataClass, FName Field);
bool BindDefaults(Flow& G, UObject* Registry);
void Begin(Flow& G, UClass* DataClass, FName Field);
void Take(Flow& G, UClass* DataClass, FName Field);
void Discard(Flow& G, FName Field);
}
