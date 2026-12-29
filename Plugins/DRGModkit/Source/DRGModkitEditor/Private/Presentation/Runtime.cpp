#include "Presentation.h"
#include "Common/DRGChecks.h"
#include "Animation/AnimInstance.h"
#include "Animation/AnimMontage.h"
#include "Animation/AnimSequence.h"
#include "Components/SkeletalMeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "K2Node_DynamicCast.h"
#include "K2Node_ExecutionSequence.h"
#include "Materials/Material.h"

namespace DRGPresentation
{
namespace Dressing
{
struct FView
{
    bool Character = false;
    bool HideOriginal = true;
    FString Socket = TEXT("None");
    FString HideBone;
    FVector Location = FVector::ZeroVector;
    FVector Rotation = FVector::ZeroVector;
    FVector Scale = FVector::OneVector;

    bool Read(const FJsonObject& Equipment, const TCHAR* Name)
    {
        const TSharedPtr<FJsonObject>* View = nullptr;
        if (!Equipment.TryGetObjectField(Name, View)) return false;
        FString Parent;
        (*View)->TryGetStringField(TEXT("parent"), Parent);
        Character = Parent == TEXT("character");
        (*View)->TryGetBoolField(TEXT("hideOriginal"), HideOriginal);
        (*View)->TryGetStringField(TEXT("socket"), Socket);
        (*View)->TryGetStringField(TEXT("hideBone"), HideBone);
        auto Vector = [&](const TCHAR* Key, FVector& Result)
        {
            if (!(*View)->HasField(Key)) return true;
            const TArray<TSharedPtr<FJsonValue>>* Values = nullptr;
            if (!(*View)->TryGetArrayField(Key, Values) || Values->Num() != 3) return false;
            for (int32 Axis = 0; Axis < 3; ++Axis)
            {
                double Number = 0;
                if (!(*Values)[Axis]->TryGetNumber(Number)) return false;
                Result[Axis] = static_cast<float>(Number);
            }
            return !Result.ContainsNaN();
        };
        return Vector(TEXT("location"), Location) && Vector(TEXT("rotation"), Rotation) && Vector(TEXT("scale"), Scale);
    }
};

struct FSettings
{
    UClass* Target = nullptr;
    FView First, Third;
    FString Slot = TEXT("DefaultSlot");
    double Rate = 1., BlendIn = .15, BlendOut = .22;
    FName Inspect;

    bool Read(const FRecipe& R)
    {
        const TSharedPtr<FJsonObject>* Object = nullptr;
        if (R.Data->HasField(TEXT("animation")))
        {
            if (!R.Clip || !R.Data->TryGetObjectField(TEXT("animation"), Object)) return false;
            (*Object)->TryGetStringField(TEXT("slot"), Slot);
            (*Object)->TryGetNumberField(TEXT("rate"), Rate);
            (*Object)->TryGetNumberField(TEXT("blendIn"), BlendIn);
            (*Object)->TryGetNumberField(TEXT("blendOut"), BlendOut);
        }
        if (!R.Data->HasField(TEXT("equipment"))) return true;
        FString Name;
        if (!R.Model || !R.Data->TryGetObjectField(TEXT("equipment"), Object) ||
            !(*Object)->TryGetStringField(TEXT("target"), Name) || !First.Read(**Object, TEXT("first")) ||
            !Third.Read(**Object, TEXT("third"))) return false;
        Target = FindObject<UClass>(nullptr, *(TEXT("/Script/FSD.") + Name));
        if (!Target || !Target->IsChildOf(FSD(TEXT("AnimatedItem"))))
        {
            UE_LOG(LogTemp, Error, TEXT("equipment.target must derive from /Script/FSD.AnimatedItem: %s"), *Name);
            return false;
        }
        // Not every AnimatedItem has a TP inspect. Match only an actual reflected montage,
        // never a guessed asset name or an arbitrary active animation on another player.
        for (FName Candidate : {FName("TPGunslingAnim"), FName("TPGunsling"), FName("TP_Gunsling")})
        {
            const auto* P = FindFProperty<FObjectProperty>(Target, Candidate);
            if (P && P->HasAnyPropertyFlags(CPF_BlueprintVisible) && P->PropertyClass->IsChildOf(UAnimMontage::StaticClass()))
            {
                Inspect = Candidate;
                break;
            }
        }
        return true;
    }
};

// Branch guards in the first sequence output must not skip the next cleanup or update.
static Pin Next(Flow& G)
{
    auto* Node = G.New<UK2Node_ExecutionSequence>();
    Node->AllocateDefaultPins();
    Wire(G.Out, Port(Node, K2::PN_Execute));
    G.Resume(Node->GetThenPinGivenIndex(0));
    return Node->GetThenPinGivenIndex(1);
}

static Pin Enter(Flow& G) { return Port(G.Out->GetOwningNode(), K2::PN_Execute); }

static Pin AddComponent(Flow& G, Pin Owner, UClass* Class)
{
    return G.Method(Owner, "AddComponentByClass", {{"Class", Class}, {"bManualAttachment", "true"},
        {"RelativeTransform", G.Call(Math::StaticClass(), "MakeTransform")}});
}

static void Fields(Flow& G, const FRecipe& R, const FSettings& S)
{
    G.Obj("SampleItem", FSD(TEXT("Item")));
    G.Obj("BoundItem", FSD(TEXT("Item")));
    for (FName Name : {FName("PresentationBound"), FName("SampleFirst"), FName("BoundFirst"), FName("IsFiring")})
        G.Field(Name, K2::PC_Boolean);
    if (S.Target)
    {
        G.Obj("Replacement", UStaticMeshComponent::StaticClass());
        G.Obj("StockMesh", USkeletalMeshComponent::StaticClass());
        G.Obj("BodyMesh", USkeletalMeshComponent::StaticClass());
        G.Field("SuppressedBone", K2::PC_Name);
        G.Field("RestoreStock", K2::PC_Boolean);
        G.Field("WasOnlyOwner", K2::PC_Boolean);
        G.Field("WasOwnerHidden", K2::PC_Boolean);
    }
    if (R.Clip)
    {
        G.Obj("ActionInstance", UAnimInstance::StaticClass());
        G.Obj("ActionMontage", UAnimMontage::StaticClass());
        G.Field("CycleHeld", K2::PC_Boolean);
        G.Field("CyclePressed", K2::PC_Boolean);
        G.Field("ActionPlaying", K2::PC_Boolean);
        G.Field("NativeInspect", K2::PC_Boolean);
    }
    EffectFields(G, R);
}

static Pin Transform(Flow& G, const FView& View)
{
    auto Vector = [&](const FVector& V)
    {
        return G.Call(Math::StaticClass(), "MakeVector", {{"X", V.X}, {"Y", V.Y}, {"Z", V.Z}});
    };
    Pin Rot = G.Call(Math::StaticClass(), "MakeRotator", {
        {"Pitch", View.Rotation.X}, {"Yaw", View.Rotation.Y}, {"Roll", View.Rotation.Z}});
    return G.Call(Math::StaticClass(), "MakeTransform", {
        {"Location", Vector(View.Location)}, {"Rotation", Rot}, {"Scale", Vector(View.Scale)}});
}

static void Fit(Flow& G, const FRecipe& R, const FView& View, bool First)
{
    G.CustomEvent(First ? "FitFirst" : "FitThird");
    Pin Stock = G.Get("StockMesh"), Body = G.Get("BodyMesh");
    Pin Parent = View.Character ? Body : Stock;
    UClass* Class = First ? FSD(TEXT("FirstPersonStaticMeshComponent")) : UStaticMeshComponent::StaticClass();
    Pin Owner = G.Call(UActorComponent::StaticClass(), "GetOwner");
    Pin Added = AddComponent(G, Owner, Class);
    G.Set("Replacement", G.CastTo(UStaticMeshComponent::StaticClass(), Added));
    Pin Part = G.Get("Replacement");
    G.Branch(G.Valid(Part));
    G.Method(Part, "SetVisibility", {{"bNewVisibility", "false"}});
    G.Method(Part, "SetCollisionProfileName", {{"InCollisionProfileName", "NoCollision"}});
    G.Method(Part, "SetGenerateOverlapEvents", {{"bInGenerateOverlapEvents", "false"}});
    if (First)
    {
        G.Method(Part, "SetOnlyOwnerSee", {{"bNewOnlyOwnerSee", "true"}});
        G.Method(Part, "SetCastShadow", {{"NewCastShadow", "false"}});
    }
    G.Method(Part, "SetStaticMesh", {{"NewMesh", R.Model}});
    if (R.Material)
        for (int32 Slot = 0; Slot < R.Model->GetStaticMaterials().Num(); ++Slot)
            G.Method(Part, "SetMaterial", {{"ElementIndex", Slot}, {"Material", R.Material}});
    G.Branch(G.Method(Part, "K2_AttachToComponent", {{"Parent", Parent}, {"SocketName", View.Socket},
        {"LocationRule", "SnapToTarget"}, {"RotationRule", "SnapToTarget"}, {"ScaleRule", "SnapToTarget"},
        {"bWeldSimulatedBodies", "false"}}));
    if (View.Character && !View.HideBone.IsEmpty())
        G.Method(Part, "SetAbsolute", {{"bNewAbsoluteScale", "true"}}); // HideBone zeroes inherited bone scale.
    G.Method(Part, "K2_SetRelativeTransform", {{"NewTransform", Transform(G, View)}});
    if (View.HideOriginal)
    {
        // Exclude both owner and non-owner views, not bVisible/bHiddenInGame. Native
        // equip, holster and child effects remain free to change those flags at any time.
        G.Set("WasOnlyOwner", G.Read(Stock, "bOnlyOwnerSee"));
        G.Set("WasOwnerHidden", G.Read(Stock, "bOwnerNoSee"));
        G.Set("RestoreStock", "true");
        G.Method(Stock, "SetOnlyOwnerSee", {{"bNewOnlyOwnerSee", "true"}});
        G.Method(Stock, "SetOwnerNoSee", {{"bNewOwnerNoSee", "true"}});
    }
    G.Method(Part, "SetVisibility", {{"bNewVisibility", "true"}});
    G.Set("PresentationBound", "true");
    if (!View.HideBone.IsEmpty())
    {
        G.Branch(G.Op("GreaterEqual_IntInt", G.Method(Body, "GetBoneIndex", {{"BoneName", View.HideBone}}), 0));
        G.Branch(G.Not(G.Method(Body, "IsBoneHiddenByName", {{"BoneName", View.HideBone}})));
        G.Set("SuppressedBone", View.HideBone);
        G.Method(Body, "HideBoneByName", {{"BoneName", View.HideBone}, {"PhysBodyOption", "PBO_None"}});
    }
}

static void Unfit(Flow& G)
{
    Pin Hand = Next(G);
    Pin Stock = G.Get("StockMesh");
    G.Branch(G.Get("RestoreStock"));
    G.Branch(G.Valid(Stock));
    G.Method(Stock, "SetOnlyOwnerSee", {{"bNewOnlyOwnerSee", G.Get("WasOnlyOwner")}});
    G.Method(Stock, "SetOwnerNoSee", {{"bNewOwnerNoSee", G.Get("WasOwnerHidden")}});
    G.Resume(Hand);
    Pin Remove = Next(G);
    G.Branch(G.Op("NotEqual_NameName", G.Get("SuppressedBone"), "None"));
    G.Branch(G.Valid(G.Get("BodyMesh")));
    G.Method(G.Get("BodyMesh"), "UnHideBoneByName", {{"BoneName", G.Get("SuppressedBone")}});
    G.Resume(Remove);
    Pin Clear = Next(G);
    Pin Part = G.Get("Replacement");
    G.Branch(G.Valid(Part));
    G.Method(Part, "K2_DestroyComponent", {{"Object", G.Method(Part, "GetOwner")}});
    G.Resume(Clear);
    G.Set("RestoreStock", "false");
    G.Set("SuppressedBone", "None");
    G.Set("Replacement", "None");
    G.Set("StockMesh", "None");
    G.Set("BodyMesh", "None");
}

static void ActionEvents(Flow& G, const FRecipe& R, const FSettings& S)
{
    auto* Cycle = G.CustomEvent("SampleCycle", {{"Down", K2::PC_Boolean}});
    Pin Down = Port(Cycle, "Down", EGPD_Output);
    G.Set("CyclePressed", G.Op("BooleanAND", Down, G.Not(G.Get("CycleHeld"))));
    G.Set("CycleHeld", Down);

    G.CustomEvent("StopAction");
    Pin Clear = Next(G);
    Pin Montage = G.Get("ActionMontage"), Instance = G.Get("ActionInstance");
    G.Branch(G.Valid(Instance));
    // Montage_Stop(nullptr) stops all groups. Never use the current montage as a substitute.
    G.Branch(G.Valid(Montage));
    G.Method(Instance, "Montage_Stop", {{"InBlendOutTime", static_cast<float>(S.BlendOut)}, {"Montage", Montage}});
    G.Resume(Clear);
    G.Set("ActionPlaying", "false");
    G.Set("ActionInstance", "None");
    G.Set("ActionMontage", "None");

    auto* Start = G.CustomEvent("TryAction", {{"BodyInstance", K2::PC_Object, UAnimInstance::StaticClass()}});
    Pin Body = Port(Start, "BodyInstance", EGPD_Output);
    G.Branch(G.Get("CyclePressed"));
    G.Branch(G.Valid(Body));
    Pin Active = G.Method(Body, "GetCurrentActiveMontage");
    // UE's dynamic montage call stops the old montage in its slot group. Let every
    // unrelated TP montage win, and leave the distinct first-person instance untouched.
    G.Branch(G.Op("BooleanOR", G.Not(G.Valid(Active)), G.Get("NativeInspect")));
    Pin Started = G.Method(Body, "PlaySlotAnimationAsDynamicMontage", {
        {"Asset", R.Clip}, {"SlotNodeName", S.Slot}, {"BlendInTime", static_cast<float>(S.BlendIn)},
        {"BlendOutTime", static_cast<float>(S.BlendOut)}, {"InPlayRate", static_cast<float>(S.Rate)}, {"LoopCount", 1}});
    G.Branch(G.Valid(Started));
    G.Set("ActionInstance", Body);
    G.Set("ActionMontage", Started);
    G.Set("ActionPlaying", "true");
}

static void UpdateAction(Flow& G, const FSettings& S, Pin Player, Pin Item)
{
    Pin Local = G.Method(Player, "IsLocallyControlled");
    Pin Controller = G.CastTo(APlayerController::StaticClass(), G.Method(Player, "GetController"));
    Pin Body = G.Method(Player, "GetTPAnimInstance");
    G.Set("NativeInspect", "false");
    if (!S.Inspect.IsNone())
    {
        Pin Input = Next(G);
        G.Branch(G.Valid(Body));
        Pin Active = G.Method(Body, "GetCurrentActiveMontage");
        G.Branch(G.Valid(Active));
        G.Set("NativeInspect", G.Op("EqualEqual_ObjectObject", Active, G.Read(Item, S.Inspect)));
        G.Resume(Input);
    }

    // Sample even while movement/use blocks playback, so a held key cannot queue a pose.
    Pin Observer = G.Branch(Local);
    Pin NoController = G.Branch(G.Valid(Controller));
    G.Invoke("SampleCycle", {{"Down", G.Call(FSD(TEXT("InputFunctionLibrary")), "IsInputActionDown",
        {{"InPlayerController", Controller}, {"InActionName", "Cycleitem"}})}});
    Pin Locked = G.Branch(G.Not(G.Method(Controller, "IsLookInputIgnored")));
    Pin LocalReady = G.Out;
    G.Resume(Observer);
    G.Invoke("SampleCycle", {{"Down", G.Get("NativeInspect")}});
    Pin NoBody = G.Branch(G.Valid(Body));
    Wire(LocalReady, Enter(G));
    Pin Using = G.Branch(G.Not(G.Op("BooleanOR", G.Get("IsFiring"), G.Method(Player, "IsUsingPressed"))));
    Pin Movement = G.Method(Player, "GetMovementComponent");
    Pin NoMovement = G.Branch(G.Valid(Movement));
    Pin Airborne = G.Branch(G.Method(Movement, "IsMovingOnGround"));
    Pin Speed2 = G.Call(Math::StaticClass(), "VSizeSquared", {{"A", G.Method(Player, "GetVelocity")}});
    Pin Moving = G.Branch(G.Op("Less_FloatFloat", Speed2, 1.f));
    Pin Idle = G.Branch(G.Get("ActionPlaying"));
    Pin Changed = G.Branch(G.Op("EqualEqual_ObjectObject", G.Get("ActionInstance"), Body));
    Pin Missing = G.Branch(G.Valid(G.Get("ActionMontage")));
    Pin Finished = G.Branch(G.Method(Body, "Montage_IsPlaying", {{"Montage", G.Get("ActionMontage")}}));

    G.Resume(Idle);
    G.Invoke("TryAction", {{"BodyInstance", Body}});

    G.Resume(Finished);
    G.Branch(G.Get("ActionPlaying"));
    for (Pin Cancel : {NoController, Locked, NoBody, Using, NoMovement, Airborne, Moving, Changed, Missing})
        Wire(Cancel, Enter(G));
    G.Invoke("StopAction");
}

static void UpdateFiring(Flow& G, Pin Player, Pin Item)
{
    G.Set("IsFiring", G.Method(Player, "IsUsingItemPressed"));
    Pin Ready = Next(G);
    G.Branch(G.Not(G.Get("IsFiring")));
    G.Branch(G.Valid(Item));
    G.Set("IsFiring", G.Read(Item, "isUsing"));
    Pin Weapon = G.CastTo(FSD(TEXT("AmmoDrivenWeapon")), Item);
    G.Branch(G.Valid(Weapon));
    G.Set("IsFiring", G.Op("BooleanOR", G.Get("IsFiring"), G.Read(Weapon, "IsFiring")));
    G.Resume(Ready);
}

static void CheckParent(Flow& G, const FView& View, Pin Player, Pin Item, bool First)
{
    G.Set("StockMesh", G.Read(Item, First ? "FPMesh" : "TPMesh"));
    Pin Stock = G.Get("StockMesh");
    G.Branch(G.Valid(Stock));
    G.Branch(G.Method(Stock, "IsVisible"));
    G.Branch(G.Not(G.Read(Stock, "bHiddenInGame")));
    if (View.Character || !View.HideBone.IsEmpty())
    {
        G.Set("BodyMesh", First ? G.Method(Player, "GetFPMesh") : G.Read(Player, "Mesh"));
        G.Branch(G.Valid(G.Get("BodyMesh")));
    }
    if (!View.Socket.Equals(TEXT("None"), ESearchCase::IgnoreCase))
        G.Branch(G.Method(View.Character ? G.Get("BodyMesh") : Stock, "DoesSocketExist", {{"InSocketName", View.Socket}}));
    G.Invoke(First ? "FitFirst" : "FitThird");
}

static void Tick(Flow& G, const FRecipe& R, const FSettings& S)
{
    G.Event("ReceiveTick");
    Pin Player = G.CastTo(FSD(TEXT("PlayerCharacter")), G.Call(UActorComponent::StaticClass(), "GetOwner"));
    TArray<Pin> Release;
    Release.Add(G.Branch(G.Valid(Player)));
    Release.Add(G.Branch(G.Method(Player, "IsAlive")));
    Release.Add(G.Branch(G.Not(G.Method(Player, "IsDown"))));
    G.Set("SampleItem", G.Method(Player, "GetEquippedItem"));
    Pin Item = G.Get("SampleItem");
    if (S.Target)
    {
        Item = G.CastTo(S.Target, Item);
        Release.Add(G.Branch(G.Valid(Item)));
    }
    else
    {
        // No weapon constraint: even a player with empty hands may play the TP clip.
        Release.Add(G.Branch(G.Method(Player, "IsLocallyControlled")));
    }
    G.Set("SampleFirst", G.Op("BooleanAND", G.Method(Player, "IsLocallyControlled"),
        G.Method(S.Target ? Item : Player, "IsFirstPerson")));

    Pin Bind = Next(G);
    G.Branch(G.Get("PresentationBound"));
    Pin Changed = G.Op("NotEqual_ObjectObject", G.Get("SampleItem"), G.Get("BoundItem"));
    Pin Camera = G.Op("NotEqual_BoolBool", G.Get("SampleFirst"), G.Get("BoundFirst"));
    G.Branch(G.Op("BooleanOR", Changed, Camera));
    G.Invoke("ReleasePresentation");
    G.Resume(Bind);
    Pin Update = Next(G);
    G.Branch(G.Not(G.Get("PresentationBound")));
    G.Set("BoundItem", G.Get("SampleItem"));
    G.Set("BoundFirst", G.Get("SampleFirst"));
    if (R.Clip) G.Set("CycleHeld", "true"); // A held action must not restart through equip/view changes.
    if (S.Target)
    {
        Pin Third = G.Branch(G.Get("BoundFirst"));
        CheckParent(G, S.First, Player, Item, true);
        G.Resume(Third);
        CheckParent(G, S.Third, Player, Item, false);
    }
    else G.Set("PresentationBound", "true");

    G.Resume(Update);
    Release.Add(G.Branch(G.Get("PresentationBound")));
    Pin Mount = nullptr;
    if (S.Target)
    {
        Mount = G.Get("Replacement");
        Release.Add(G.Branch(G.Valid(Mount)));
        Pin Stock = G.Get("StockMesh");
        Release.Add(G.Branch(G.Valid(Stock)));
        Release.Add(G.Branch(G.Method(Stock, "IsVisible")));
        Release.Add(G.Branch(G.Not(G.Read(Stock, "bHiddenInGame"))));
        Release.Add(G.Branch(G.Valid(G.Method(Mount, "GetAttachParent"))));
    }
    UpdateFiring(G, Player, G.Get("SampleItem"));
    if (R.Clip)
    {
        Pin Effects = Next(G);
        UpdateAction(G, S, Player, Item);
        G.Resume(Effects);
    }
    EffectTick(G, R, Player, G.Get("SampleItem"), Mount);

    G.Event("ReceiveEndPlay");
    G.Invoke("ReleasePresentation");
    G.Resume(Release.Pop());
    Pin Active = G.Get("PresentationBound");
    if (S.Target) Active = G.Op("BooleanOR", Active, G.Valid(G.Get("Replacement")));
    G.Branch(Active);
    for (Pin Exit : Release) Wire(Exit, Enter(G));
    G.Invoke("ReleasePresentation");
}

static UClass* MakeComponent(const FRecipe& R, const FSettings& S)
{
    Flow G(R.Package(TEXT("BP_Presentation")), UActorComponent::StaticClass());
    Fields(G, R, S);
    if (!G.Compile()) return nullptr;
    if (R.Clip) ActionEvents(G, R, S);
    if (S.Target)
    {
        Fit(G, R, S.First, true);
        Fit(G, R, S.Third, false);
    }
    if (!G.Compile()) return nullptr;
    G.CustomEvent("ReleasePresentation");
    if (R.Clip) G.Invoke("StopAction");
    EffectEnd(G, R);
    if (S.Target) Unfit(G);
    G.Set("BoundItem", "None");
    G.Set("PresentationBound", "false");
    G.Set("IsFiring", "false");
    if (!G.Compile()) return nullptr;
    Tick(G, R, S);
    if (!G.Compile()) return nullptr;
    auto* Component = G.BP->GeneratedClass->GetDefaultObject<UActorComponent>();
    Component->PrimaryComponentTick.bCanEverTick = true;
    Component->PrimaryComponentTick.bStartWithTickEnabled = true;
    Component->PrimaryComponentTick.TickGroup = TG_PostPhysics;
    return Save(G.BP) ? G.BP->GeneratedClass.Get() : nullptr;
}

static void Scan(Flow& G, UClass* Class, bool Remove)
{
    G.Event(Remove ? "ReceiveEndPlay" : "ReceiveTick");
    G.Branch(G.Not(G.Sys("IsDedicatedServer")));
    G.Call(Game::StaticClass(), "GetAllActorsOfClass", {{"ActorClass", FSD(TEXT("PlayerCharacter"))}});
    Pin Players = Port(G.Out->GetOwningNode(), "OutActors", EGPD_Output);
    G.Set("PlayerIndex", 0);
    G.Branch(G.Op("Less_IntInt", G.Get("PlayerIndex"), G.ArrayLength(Players)));
    Pin Test = Enter(G);
    Pin Advance = Next(G);
    Pin Player = G.ArrayAt(Players, G.Get("PlayerIndex"));
    G.Branch(G.Valid(Player));
    Pin Existing = G.Method(Player, "GetComponentByClass", {{"ComponentClass", Class}});
    if (Remove)
    {
        G.Branch(G.Valid(Existing));
        G.Method(Existing, "K2_DestroyComponent", {{"Object", Player}});
    }
    else
    {
        G.Branch(G.Not(G.Valid(Existing)));
        AddComponent(G, Player, Class);
    }
    G.Resume(Advance);
    G.Set("PlayerIndex", G.Op("Add_IntInt", G.Get("PlayerIndex"), 1));
    Wire(G.Out, Test);
}

static bool MakeEntry(const FRecipe& R, UClass* Component)
{
    Flow G(R.Package(TEXT("InitCave")));
    G.Field("PlayerIndex", K2::PC_Int);
    if (!G.Compile()) return false;
    Scan(G, Component, false);
    Scan(G, Component, true);
    if (!G.Compile()) return false;
    G.BP->GeneratedClass->GetDefaultObject<AActor>()->PrimaryActorTick.TickInterval = .2f;
    return Save(G.BP);
}

static bool Fail(const TCHAR* Reason)
{
    UE_LOG(LogTemp, Error, TEXT("Presentation runtime: %s"), Reason);
    return false;
}

static bool HasScript(UClass* Class, FName Event)
{
    auto* Function = Class->FindFunctionByName(Event);
    return Function && Function->Script.Num() && Function->GetOwnerClass() == Class;
}

// The SDK has no retail anim graph. Exercise the saved input edge and real montage
// playback on the declared skeleton, without pretending this verifies the slot's pose.
static bool ExerciseAction(const FRecipe& R, const FSettings& S, UActorComponent* State, USkeletalMeshComponent* Mesh)
{
    UClass* Class = State->GetClass();
    auto* Playing = FindFProperty<FBoolProperty>(Class, "ActionPlaying");
    auto* Saved = FindFProperty<FObjectPropertyBase>(Class, "ActionMontage");
    if (!Playing || !Saved || !R.Clip->GetSkeleton() || !HasScript(Class, "SampleCycle") ||
        !HasScript(Class, "TryAction") || !HasScript(Class, "StopAction")) return Fail(TEXT("action bytecode or skeleton"));
    auto* Body = NewObject<UAnimInstance>(Mesh);
    Body->CurrentSkeleton = R.Clip->GetSkeleton();
    auto Input = [&](bool Down)
    {
        State->ProcessEvent(Class->FindFunctionByName("SampleCycle"), &Down);
        State->ProcessEvent(Class->FindFunctionByName("TryAction"), &Body);
    };
    Input(false);
    Input(true);
    auto* Active = Body->GetCurrentActiveMontage();
    if (!Active || Active != Saved->GetObjectPropertyValue_InContainer(State) || !Playing->GetPropertyValue_InContainer(State) ||
        !FMath::IsNearlyEqual(Body->Montage_GetPlayRate(Active), static_cast<float>(S.Rate)) ||
        !FMath::IsNearlyEqual(Active->BlendIn.GetBlendTime(), static_cast<float>(S.BlendIn)) ||
        !FMath::IsNearlyEqual(Active->BlendOut.GetBlendTime(), static_cast<float>(S.BlendOut)) ||
        Active->SlotAnimTracks.Num() != 1 || Active->SlotAnimTracks[0].SlotName != FName(*S.Slot))
        return Fail(TEXT("montage playback, slot, rate or blend"));
    const auto& Segments = Active->SlotAnimTracks[0].AnimTrack.AnimSegments;
    if (Segments.Num() != 1 || Segments[0].AnimReference != R.Clip || Segments[0].LoopingCount != 1)
        return Fail(TEXT("wrong animation segment"));
    State->ProcessEvent(Class->FindFunctionByName("StopAction"), nullptr);
    Input(true);
    if (Playing->GetPropertyValue_InContainer(State) || Saved->GetObjectPropertyValue_InContainer(State) ||
        Body->GetCurrentActiveMontage()) return Fail(TEXT("held input repeated after interrupt"));
    Input(false);
    Input(true);
    if (!Playing->GetPropertyValue_InContainer(State)) return Fail(TEXT("new action edge ignored"));
    // An unrelated montage takes over before release. Teardown must not stop it.
    auto* Other = Body->PlaySlotAnimationAsDynamicMontage(R.Clip, FName(*S.Slot));
    State->ProcessEvent(Class->FindFunctionByName("ReleasePresentation"), nullptr);
    if (!Other || Body->GetCurrentActiveMontage() != Other || Playing->GetPropertyValue_InContainer(State))
        return Fail(TEXT("non-owned montage interrupted"));
    Body->Montage_Stop(0.f, Other);
    return true;
}

static bool ExerciseView(const FRecipe& R, const FView& View, bool First, UActorComponent* State,
    USkeletalMeshComponent* Stock, USkeletalMeshComponent* Body)
{
    UClass* Class = State->GetClass();
    FName Event = First ? "FitFirst" : "FitThird";
    auto* Original = FindFProperty<FObjectPropertyBase>(Class, "StockMesh");
    auto* Arms = FindFProperty<FObjectPropertyBase>(Class, "BodyMesh");
    auto* Replacement = FindFProperty<FObjectPropertyBase>(Class, "Replacement");
    if (!Original || !Arms || !Replacement || !HasScript(Class, Event)) return Fail(TEXT("equipment bytecode"));
    Stock->SetVisibility(true);
    Stock->SetOnlyOwnerSee(First);
    Stock->SetOwnerNoSee(!First);
    Original->SetObjectPropertyValue_InContainer(State, Stock);
    Arms->SetObjectPropertyValue_InContainer(State, Body);
    State->ProcessEvent(Class->FindFunctionByName(Event), nullptr);
    auto* Part = Cast<UStaticMeshComponent>(Replacement->GetObjectPropertyValue_InContainer(State));
    const FTransform Expected(FRotator(View.Rotation.X, View.Rotation.Y, View.Rotation.Z), View.Location, View.Scale);
    if (!IsValid(Part) || Part->GetAttachParent() != (View.Character ? Body : Stock) ||
        Part->GetAttachSocketName() != FName(*View.Socket) || !Part->GetRelativeTransform().Equals(Expected, .001f) ||
        Part->IsA(FSD(TEXT("FirstPersonStaticMeshComponent"))) != First || !Part->IsVisible() || Part->IsCollisionEnabled() ||
        Part->GetStaticMesh() != R.Model || (R.Material && Part->GetMaterial(0) != R.Material) ||
        Stock->bOnlyOwnerSee != (View.HideOriginal || First) || Stock->bOwnerNoSee != (View.HideOriginal || !First))
        return Fail(First ? TEXT("first person mount") : TEXT("third person mount"));
    Stock->SetVisibility(false); // Native holstering occurs before release.
    State->ProcessEvent(Class->FindFunctionByName("ReleasePresentation"), nullptr);
    if (IsValid(Part) || Replacement->GetObjectPropertyValue_InContainer(State) || Stock->IsVisible() ||
        Stock->bOnlyOwnerSee != First || Stock->bOwnerNoSee != !First) return Fail(TEXT("equipment cleanup"));
    return true;
}

static bool Exercise(UWorld* World, const FRecipe& R, const FSettings& S, UClass* Entry, UClass* Class)
{
    auto* Actor = World->SpawnActor<AActor>(Entry);
    if (!Actor || !Actor->PrimaryActorTick.bCanEverTick) return Fail(TEXT("entry tick"));
    float Delta = .21f;
    auto ScanPlayers = [&]() { Actor->ProcessEvent(Entry->FindFunctionByName("ReceiveTick"), &Delta); };
    ScanPlayers();
    auto* BP = FKismetEditorUtilities::CreateBlueprint(FSD(TEXT("PlayerCharacter")),
        CreatePackage(TEXT("/Temp/DRGPresentation/SDKPlayer")), "SDKPlayer", BPTYPE_Normal,
        UBlueprint::StaticClass(), UBlueprintGeneratedClass::StaticClass());
    if (!BP || !CompileBlueprint(BP)) return Fail(TEXT("SDK player class"));
    auto* Player = World->SpawnActor<AActor>(BP->GeneratedClass);
    if (!Player) return Fail(TEXT("SDK player spawn"));
    Player->DispatchBeginPlay();
    ScanPlayers();
    ScanPlayers();
    auto* State = Player->GetComponentByClass(Class);
    if (!State || Player->K2_GetComponentsByClass(Class).Num() != 1 || !State->HasBegunPlay() ||
        !State->IsComponentTickEnabled() || !State->PrimaryComponentTick.IsTickFunctionRegistered())
        return Fail(TEXT("expected one ticking player component"));
    State->TickComponent(Delta, LEVELTICK_All, &State->PrimaryComponentTick);
    auto* Body = NewObject<USkeletalMeshComponent>(Player);
    Body->RegisterComponent();
    if (R.Clip && !ExerciseAction(R, S, State, Body)) return false;
    if (S.Target)
    {
        auto* Stock = NewObject<USkeletalMeshComponent>(Player);
        Stock->RegisterComponent();
        if (!ExerciseView(R, S.First, true, State, Stock, Body) ||
            !ExerciseView(R, S.Third, false, State, Stock, Body)) return false;
    }
    auto Reason = EEndPlayReason::LevelTransition;
    Actor->ProcessEvent(Entry->FindFunctionByName("ReceiveEndPlay"), &Reason);
    if (IsValid(State) || Player->GetComponentByClass(Class)) return Fail(TEXT("entry teardown"));
    UE_LOG(LogTemp, Display, TEXT("DRG_PRESENTATION_RUNTIME_OK: late player, dedup, teardown; equipment=%d animation=%d"),
        S.Target != nullptr, R.Clip != nullptr);
    return true;
}

static bool Reload(const FRecipe& R, const FSettings& S)
{
    auto Load = [&](const FString& Name)
    {
        return LoadObject<UBlueprint>(nullptr, *(R.Package(Name) + TEXT(".") + Name));
    };
    UBlueprint* Entry = Load(TEXT("InitCave"));
    UBlueprint* State = Load(TEXT("BP_Presentation"));
    if (!Entry || !State || !Entry->GeneratedClass || !State->GeneratedClass ||
        Entry->ParentClass != AActor::StaticClass() || State->ParentClass != UActorComponent::StaticClass())
        return Fail(TEXT("missing runtime blueprint or wrong parent"));
    for (auto* BP : {Entry, State})
        if (!HasScript(BP->GeneratedClass, "ReceiveTick") || !HasScript(BP->GeneratedClass, "ReceiveEndPlay"))
            return Fail(TEXT("missing tick/end-play bytecode"));
    if (!HasScript(State->GeneratedClass, "ReleasePresentation") || !VerifyEffects(R, State))
        return Fail(TEXT("release or effects"));
    if (S.Target)
    {
        auto* Graph = FBlueprintEditorUtils::FindEventGraph(State);
        if (!Graph || !Graph->Nodes.ContainsByPredicate([&](UEdGraphNode* Node)
            {
                auto* Test = Cast<UK2Node_DynamicCast>(Node);
                return Test && Test->TargetType == S.Target && Test->GetCastResultPin()->LinkedTo.Num();
            })) return Fail(TEXT("equipment class filter"));
    }
    return DRGChecks::InWorld([&](UWorld* World) { return Exercise(World, R, S, Entry->GeneratedClass, State->GeneratedClass); });
}
}

bool Runtime(FRecipe& R, bool Verify)
{
    using namespace Dressing;
    if (!R.Data->HasField(TEXT("equipment")) && !R.Data->HasField(TEXT("animation"))) return true;
    FSettings Settings;
    if (!Settings.Read(R)) return Fail(TEXT("invalid equipment or animation recipe"));
    if (Verify) return Reload(R, Settings);
    if (!CanCreatePackage(R.Package(TEXT("InitCave"))) || !CanCreatePackage(R.Package(TEXT("BP_Presentation")))) return false;
    UClass* State = MakeComponent(R, Settings);
    return State && MakeEntry(R, State);
}
}
