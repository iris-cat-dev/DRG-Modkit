#pragma once

#include "Common/DRGGraph.h"
#include "Dom/JsonObject.h"

class UAnimSequence;
class UMaterial;
class UParticleSystem;
class USoundCue;
class UStaticMesh;

namespace DRGPresentation
{
using namespace DRGModkit;

// References are resolved in dependency order, both during creation and in a fresh editor.
struct FRecipe
{
    FString Id;
    TSharedPtr<FJsonObject> Data;
    UStaticMesh* Model = nullptr;
    USoundCue* Cue = nullptr;
    UAnimSequence* Clip = nullptr;
    UMaterial* Material = nullptr;
    UParticleSystem* Particles = nullptr;

    FString Package(const FString& Asset) const { return TEXT("/Game/") + Id / Asset; }
};

bool ReadRecipe(FRecipe& R, const FString& Params, const TCHAR* Generator);
bool Media(FRecipe& R, bool Verify);
bool Animation(FRecipe& R, bool Verify);
bool Effects(FRecipe& R, bool Verify);
bool VerifyEffects(const FRecipe& R, UBlueprint* BP);
bool Preview(FRecipe& R, bool Verify);
bool Runtime(FRecipe& R, bool Verify);
void EffectFields(Flow& G, const FRecipe& R);
void EffectTick(Flow& G, const FRecipe& R, Pin Player, Pin Item, Pin Mount);
void EffectEnd(Flow& G, const FRecipe& R);
}
