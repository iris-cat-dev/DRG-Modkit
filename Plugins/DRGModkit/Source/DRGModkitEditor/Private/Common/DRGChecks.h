#pragma once

#include "CoreMinimal.h"

class APlayerController;
class SWidget;
class UUserWidget;
class UWorld;

namespace DRGChecks
{
// Runs synchronously in a fresh SDK world with an offscreen viewport overlay and no players.
// Release any Slate references before returning from Body.
bool InWorld(TFunctionRef<bool(UWorld*)> Body);
APlayerController* AddLocalPlayer(UWorld* World);

// Fill receives initialized memory for the actual reflected signature. False if no live listener.
bool Signal(UObject* Source, FName Delegate, TFunction<void(UFunction*, void*)> Fill = {});

// A transient WindowWidget subclass matching the given /Game/... package, never saved or registered.
UUserWidget* Window(APlayerController* PC, const FString& PackagePath);
// Keep the returned Slate tree alive while checking visibility, desired sizes and button callbacks.
TSharedRef<SWidget> Prepass(UUserWidget* Panel);
// Broadcasts a visible, enabled button's OnClicked; does not simulate pointer hit testing.
bool Click(UUserWidget* Panel, FName ButtonName);
bool Render(UUserWidget* Panel, FIntPoint Size, const FString& AbsolutePngPath);
}
