#include "Presentation/Presentation.h"
#include "Components/AudioComponent.h"
#include "Particles/ParticleSystem.h"
#include "Particles/ParticleSystemComponent.h"
#include "Sound/SoundCue.h"

namespace DRGPresentation
{
namespace FX
{
struct FChannel
{
    const TCHAR* Key;
    FName Held;
    FName Handle;
    FName Spawn;
    FName Stop;

    FName Trigger(const FRecipe& R) const
    {
        FString Event;
        if (!R.Data->GetObjectField(Key)->TryGetStringField(TEXT("trigger"), Event))
            return R.Data->HasField(TEXT("equipment")) ? "IsFiring" : "ActionPlaying";
        return Event == TEXT("action") ? "ActionPlaying" : "IsFiring";
    }
};

static const FChannel Audio{TEXT("sound"), "AudioHeld", "PlayingSound", "SpawnSound2D", "Stop"};
static const FChannel BurstFX{TEXT("particles"), "BurstHeld", "PlayingBurst", "SpawnEmitterAtLocation", "Deactivate"};

struct FSound
{
    float Volume, Pitch, ByAim;

    explicit FSound(const FRecipe& R)
    {
        const auto& Data = R.Data->GetObjectField(Audio.Key);
        Volume = Data->HasField(TEXT("volume")) ? float(Data->GetNumberField(TEXT("volume"))) : 1.f;
        Pitch = Data->HasField(TEXT("pitch")) ? float(Data->GetNumberField(TEXT("pitch"))) : 1.f;
        ByAim = Data->HasField(TEXT("pitchByAim")) ? float(Data->GetNumberField(TEXT("pitchByAim"))) : 0.f;
    }
};

// Flow::Call returns the ReturnValue pin. These two native functions have out parameters only.
static UK2Node_CallFunction* Outputs(Flow& G, UClass* Type, FName Name)
{
    auto* Node = G.New<UK2Node_CallFunction>();
    Node->SetFromFunction(Type->FindFunctionByName(Name));
    Node->AllocateDefaultPins();
    if (!Node->IsNodePure()) G.Step(Node);
    return Node;
}

static Value PitchAtStart(Flow& G, Pin Player, const FSound& S)
{
    if (S.ByAim == 0.f) return S.Pitch;
    auto* Split = Outputs(G, Math::StaticClass(), "BreakRotator");
    Wire(G.Method(Player, "GetBaseAimRotation"), Port(Split, "InRot"));
    Pin Angle = G.Call(Math::StaticClass(), "NormalizeAxis", {{"Angle", Port(Split, "Pitch", EGPD_Output)}});
    Pin Pitch = G.Call(Math::StaticClass(), "MapRangeClamped", {{"Value", Angle}, {"InRangeA", -90.f},
        {"InRangeB", 90.f}, {"OutRangeA", S.Pitch - S.ByAim}, {"OutRangeB", S.Pitch + S.ByAim}});
    return G.Call(Math::StaticClass(), "FClamp", {{"Value", Pitch}, {"Min", .4f}, {"Max", 2.f}});
}

static Pin Origin(Flow& G, Pin Player, Pin Mount)
{
    if (Mount) return G.Method(Mount, "K2_GetComponentLocation");
    // A standalone action has no mount. Place the burst in front of the eyes, outside the body.
    auto* View = Outputs(G, AActor::StaticClass(), "GetActorEyesViewPoint");
    Wire(Player, Port(View, K2::PN_Self));
    Pin Forward = G.Call(Math::StaticClass(), "GetForwardVector", {{"InRot", Port(View, "OutRotation", EGPD_Output)}});
    return G.Op("Add_VectorVector", Port(View, "OutLocation", EGPD_Output), G.Op("Multiply_VectorFloat", Forward, 75.f));
}

static Pin Stop(Flow& G, const FChannel& Channel)
{
    Pin Component = G.Get(Channel.Handle);
    Pin Expired = G.Branch(G.Valid(Component));
    G.Method(Component, Channel.Stop);
    return Expired;
}

static void Trigger(Flow& G, const FRecipe& R, const FChannel& Channel, Pin Player, Pin Mount)
{
    const FName Source = Channel.Trigger(R);
    Pin Rising = G.Op("BooleanAND", G.Get(Source), G.Not(G.Get(Channel.Held)));
    const bool LocalAudio = &Channel == &Audio;
    if (LocalAudio) Rising = G.Op("BooleanAND", Rising, G.Method(Player, "IsLocallyControlled"));
    Pin Skip = G.Branch(Rising);
    Pin Expired;
    Pin Component;
    if (LocalAudio)
    {
        const FSound S(R);
        Value Pitch = PitchAtStart(G, Player, S);
        Expired = Stop(G, Channel);
        Component = G.Call(Game::StaticClass(), Channel.Spawn, {{"Sound", R.Cue}, {"VolumeMultiplier", S.Volume},
            {"PitchMultiplier", MoveTemp(Pitch)}, {"bAutoDestroy", "true"}});
    }
    else
    {
        Pin Location = Origin(G, Player, Mount);
        Expired = Stop(G, Channel);
        Component = G.Call(Game::StaticClass(), Channel.Spawn, {{"EmitterTemplate", R.Particles},
            {"Location", Location}, {"bAutoDestroy", "true"}});
    }
    Wire(Expired, Port(Component->GetOwningNode(), K2::PN_Execute));
    G.Set(Channel.Handle, Component);
    // A completed one-shot can already be invalid while input is still held. Only the edge rearms it.
    G.Set(Channel.Held, G.Get(Source));
    Wire(Skip, Port(G.Out->GetOwningNode(), K2::PN_Execute));
}

static Pin InputOf(UEdGraphNode* Node, FName Name)
{
    return Node ? Node->FindPin(Name, EGPD_Input) : nullptr;
}

static UEdGraphNode* SourceOf(UEdGraphNode* Node, FName Name)
{
    Pin Input = InputOf(Node, Name);
    return Input && Input->LinkedTo.Num() == 1 ? Input->LinkedTo[0]->GetOwningNode() : nullptr;
}

static bool IsCall(UEdGraphNode* Node, FName Name)
{
    auto* Call = Cast<UK2Node_CallFunction>(Node);
    return Call && Call->GetFunctionName() == Name;
}

static bool Reads(UEdGraphNode* Node, FName Name)
{
    auto* Get = Cast<UK2Node_VariableGet>(Node);
    return Get && Get->VariableReference.GetMemberName() == Name;
}

static bool NumberAt(UEdGraphNode* Node, FName Name, float Expected)
{
    Pin Input = InputOf(Node, Name);
    float Value;
    return Input && !Input->LinkedTo.Num() && LexTryParseString(Value, *Input->DefaultValue) &&
        FMath::IsNearlyEqual(Value, Expected, .00001f);
}

static bool CheckSound(UEdGraphNode* Spawn, const FRecipe& R)
{
    const FSound S(R);
    if (!NumberAt(Spawn, "VolumeMultiplier", S.Volume)) return false;
    if (S.ByAim == 0.f) return NumberAt(Spawn, "PitchMultiplier", S.Pitch);
    auto* Limit = SourceOf(Spawn, "PitchMultiplier");
    auto* Map = SourceOf(Limit, "Value");
    auto* Axis = SourceOf(Map, "Value");
    auto* Rotator = SourceOf(Axis, "Angle");
    return IsCall(Limit, "FClamp") && NumberAt(Limit, "Min", .4f) && NumberAt(Limit, "Max", 2.f) &&
        IsCall(Map, "MapRangeClamped") && NumberAt(Map, "InRangeA", -90.f) && NumberAt(Map, "InRangeB", 90.f) &&
        NumberAt(Map, "OutRangeA", S.Pitch - S.ByAim) && NumberAt(Map, "OutRangeB", S.Pitch + S.ByAim) &&
        IsCall(Axis, "NormalizeAxis") && IsCall(Rotator, "BreakRotator") && IsCall(SourceOf(Rotator, "InRot"), "GetBaseAimRotation");
}

// Only inspect nodes that actually run on the indicated execution wire, never detached calls.
static TSet<UEdGraphNode*> Execution(UEdGraph* Graph, FName Name)
{
    TArray<UEdGraphNode*> Pending;
    TSet<UEdGraphNode*> Reached;
    for (auto* Node : Graph->Nodes)
        if (auto* Event = Cast<UK2Node_Event>(Node))
            if (Event->GetFunctionName() == Name) Pending.Add(Event);
    while (Pending.Num())
    {
        auto* Node = Pending.Pop(false);
        if (Reached.Contains(Node)) continue;
        Reached.Add(Node);
        for (Pin P : Node->Pins)
            if (P->Direction == EGPD_Output && P->PinType.PinCategory == K2::PC_Exec)
                for (Pin Other : P->LinkedTo) Pending.Add(Other->GetOwningNode());
    }
    return Reached;
}

static bool CheckChannel(const FRecipe& R, const FChannel& Channel, const TSet<UEdGraphNode*>& Update,
                         const TSet<UEdGraphNode*>& Release)
{
    const bool LocalAudio = &Channel == &Audio;
    const FName Source = Channel.Trigger(R);
    UEdGraphNode* Spawn = nullptr;
    bool Edge = false, Held = false, Stored = false, Stopped = false, Cleared = false;
    for (auto* Node : Update)
    {
        if (IsCall(Node, Channel.Spawn))
        {
            if (Spawn) return false;
            Spawn = Node;
        }
        if (auto* Branch = Cast<UK2Node_IfThenElse>(Node))
        {
            auto* Gate = SourceOf(Branch, K2::PN_Condition);
            if (LocalAudio)
            {
                if (!IsCall(Gate, "BooleanAND") || !IsCall(SourceOf(Gate, "B"), "IsLocallyControlled")) continue;
                Gate = SourceOf(Gate, "A");
            }
            auto* Negate = SourceOf(Gate, "B");
            Edge |= IsCall(Gate, "BooleanAND") && Reads(SourceOf(Gate, "A"), Source) &&
                IsCall(Negate, "Not_PreBool") && Reads(SourceOf(Negate, "A"), Channel.Held);
        }
        if (auto* Set = Cast<UK2Node_VariableSet>(Node))
        {
            const FName Name = Set->VariableReference.GetMemberName();
            Held |= Name == Channel.Held && Reads(SourceOf(Set, Name), Source);
            Stored |= Name == Channel.Handle && IsCall(SourceOf(Set, Name), Channel.Spawn);
        }
    }
    for (auto* Node : Release)
    {
        Stopped |= IsCall(Node, Channel.Stop) && Reads(SourceOf(Node, K2::PN_Self), Channel.Handle);
        if (auto* Set = Cast<UK2Node_VariableSet>(Node))
            Cleared |= Set->VariableReference.GetMemberName() == Channel.Handle && !SourceOf(Set, Channel.Handle);
    }
    Pin Asset = InputOf(Spawn, LocalAudio ? "Sound" : "EmitterTemplate");
    if (!Edge || !Held || !Stored || !Stopped || !Cleared || !Asset) return false;
    if (LocalAudio) return Asset->DefaultObject == R.Cue && CheckSound(Spawn, R);
    return Asset->DefaultObject == R.Particles && IsCall(SourceOf(Spawn, "Location"),
        R.Data->HasField(TEXT("equipment")) ? "K2_GetComponentLocation" : "Add_VectorVector");
}
}

void EffectFields(Flow& G, const FRecipe& R)
{
    for (const auto* Channel : {&FX::Audio, &FX::BurstFX})
    {
        if (!R.Data->HasField(Channel->Key)) continue;
        G.Obj(Channel->Handle, Channel == &FX::Audio ? UAudioComponent::StaticClass() : UParticleSystemComponent::StaticClass());
        G.Field(Channel->Held, K2::PC_Boolean);
    }
}

void EffectTick(Flow& G, const FRecipe& R, Pin Player, Pin Item, Pin Mount)
{
    // Runtime samples the equipped item into IsFiring before dispatching effects.
    for (const auto* Channel : {&FX::Audio, &FX::BurstFX})
        if (R.Data->HasField(Channel->Key)) FX::Trigger(G, R, *Channel, Player, Mount);
}

void EffectEnd(Flow& G, const FRecipe& R)
{
    for (const auto* Channel : {&FX::Audio, &FX::BurstFX})
    {
        if (!R.Data->HasField(Channel->Key)) continue;
        Pin Expired = FX::Stop(G, *Channel);
        G.Set(Channel->Handle, "None");
        Wire(Expired, Port(G.Out->GetOwningNode(), K2::PN_Execute));
        // A camera switch can release and remount the same firing weapon within one tick.
        G.Set(Channel->Held, Channel->Trigger(R) == "IsFiring" ? "true" : "false");
    }
}

bool VerifyEffects(const FRecipe& R, UBlueprint* BP)
{
    if (!R.Data->HasField(TEXT("sound")) && !R.Data->HasField(TEXT("particles"))) return true;
    auto* Graph = BP ? FBlueprintEditorUtils::FindEventGraph(BP) : nullptr;
    if (!Graph || !BP->GeneratedClass) return false;
    const auto Update = FX::Execution(Graph, "ReceiveTick");
    const auto Release = FX::Execution(Graph, "ReleasePresentation");
    for (const auto* Channel : {&FX::Audio, &FX::BurstFX})
    {
        if (!R.Data->HasField(Channel->Key)) continue;
        if (!FX::CheckChannel(R, *Channel, Update, Release))
        {
            UE_LOG(LogTemp, Error, TEXT("Presentation: invalid %s trigger, asset or cleanup on %s"), Channel->Key, *BP->GetName());
            return false;
        }
    }
    return true;
}
}
