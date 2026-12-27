#include "DRGPeerCommandlet.h"
#include "Common/DRGGraph.h"
#include "ModHub/DRGHub.h"
#include "Engine/GameInstance.h"
#include "Engine/LatentActionManager.h"
#include "Engine/World.h"
#include "FindInBlueprintManager.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/SaveGame.h"
#include "Kismet/KismetGuidLibrary.h"
#include "Kismet/KismetStringLibrary.h"
#include "Misc/PackageName.h"

DEFINE_LOG_CATEGORY_STATIC(LogDRGPeer, Log, All);

namespace DRGPeer
{
using namespace DRGModkit;
using DRGHub::ReadField;
using DRGHub::WriteField;
using Strings = UKismetStringLibrary;

constexpr int32 PacketCount = 8;
constexpr int32 RequiredSamples = 3;
// UKismetGuidLibrary returns 32 hex digits. Only one packet, never the
// accumulated transcript, crosses the network: <session>:<1..8>:<value>;
constexpr int32 PacketLength = 32 + 1 + 1 + 1 + 32 + 1;

static bool ValidId(const FString& Id)
{
    if (Id.IsEmpty() || Id.Len() > 40) return false;
    for (int32 Index = 0; Index < Id.Len(); ++Index)
    {
        const TCHAR C = Id[Index];
        if ((C >= 'a' && C <= 'z') || (C >= 'A' && C <= 'Z')) continue;
        if (!Index || (C != '_' && !(C >= '0' && C <= '9'))) return false;
    }
    return true;
}

static Pin GuidString(Flow& G)
{
    auto* Library = UKismetGuidLibrary::StaticClass();
    return G.Call(Library, "Conv_GuidToString", {{"InGuid", G.Call(Library, "NewGuid")}});
}

static Pin Append(Flow& G, Value A, Value B)
{
    return G.Call(Strings::StaticClass(), "Concat_StrStr", {{"A", A}, {"B", B}});
}

static Pin History(Flow& G)
{
    return ReadField(G, G.Get("PeerRecord"), "PeerPackets");
}

static void RecordPacket(Flow& G)
{
    WriteField(G, G.Get("PeerRecord"), "PeerPackets", Append(G, History(G), G.Get("PeerPacket")));
    G.Set("PeerSamples", G.Op("Add_IntInt", G.Get("PeerSamples"), 1));
}

static void Store(Flow& G, const FString& Slot, const TCHAR* Marker)
{
    G.Branch(G.Call(Game::StaticClass(), "SaveGameToSlot",
        {{"SaveGameObject", G.Get("PeerRecord")}, {"SlotName", Slot}, {"UserIndex", 0}}));
    // SDK convenience only. No data or control flow depends on this node in Shipping.
    G.Sys("PrintString", {{"InString", Append(G, Marker, G.Get("PeerPacket"))},
        {"bPrintToScreen", "false"}, {"bPrintToLog", "true"}});
}

static void Publish(Flow& G)
{
    G.Branch(G.Call(AActor::StaticClass(), "HasAuthority"));
    WriteField(G, G.Get("PeerRecord"), "PeerSide", "Host");
    G.Set("PeerSession", GuidString(G));
    G.Sys("Delay", {{"Duration", 1.f}});
    Pin Again = Port(G.Out->GetOwningNode(), K2::PN_Execute);
    Pin Replay = G.Branch(G.Op("Less_IntInt", G.Get("PeerSamples"), PacketCount));
    Pin Prefix = G.Call(Strings::StaticClass(), "BuildString_Int", {{"AppendTo", G.Get("PeerSession")},
        {"Prefix", ":"}, {"InInt", G.Op("Add_IntInt", G.Get("PeerSamples"), 1)}, {"Suffix", ":"}});
    G.Set("PeerPacket", Append(G, Prefix, Append(G, GuidString(G), ";")));
    RecordPacket(G);
    G.Invoke("StoreHost");
    Wire(G.Out, Again);

    // Late joiners see the same challenges one at a time. The history is local
    // to the server and stops growing after the first eight publications.
    G.Resume(Replay);
    G.Set("PeerPacket", G.Call(Strings::StaticClass(), "Mid", {{"SourceString", History(G)},
        {"Start", G.Get("PeerOffset")}, {"Count", PacketLength}}));
    G.Set("PeerOffset", G.Op("Percent_IntInt", G.Op("Add_IntInt", G.Get("PeerOffset"), PacketLength),
        PacketLength * PacketCount));
    G.Invoke("StoreHost");
    Wire(G.Out, Again);
}

static void Receive(Flow& G)
{
    // A client-spawned actor also has authority; it must write neither slot.
    G.Branch(G.Not(G.Call(AActor::StaticClass(), "HasAuthority")));
    WriteField(G, G.Get("PeerRecord"), "PeerSide", "Client");
    G.Sys("Delay", {{"Duration", .2f}});
    Pin Again = Port(G.Out->GetOwningNode(), K2::PN_Execute);
    Pin Length = G.Call(Strings::StaticClass(), "Len", {{"S", G.Get("PeerPacket")}});
    Wire(G.Branch(G.Op("EqualEqual_IntInt", Length, PacketLength)), Again);
    Pin Seen = G.Call(Strings::StaticClass(), "Contains", {{"SearchIn", History(G)}, {"Substring", G.Get("PeerPacket")}});
    Wire(G.Branch(G.Not(Seen)), Again);
    RecordPacket(G);
    G.Invoke("StoreClient");
    G.Branch(G.Op("Less_IntInt", G.Get("PeerSamples"), RequiredSamples));
    Wire(G.Out, Again);
}

static bool BeaconGraph(Flow& G, UClass* RecordClass, const FString& Slot)
{
    G.Obj("PeerRecord", RecordClass);
    G.Field("PeerPacket", K2::PC_String, nullptr, true);
    G.Field("PeerSession", K2::PC_String);
    G.Field("PeerSamples", K2::PC_Int);
    G.Field("PeerOffset", K2::PC_Int);
    G.Field("PeerComplete", K2::PC_Boolean);

    G.CustomEvent("StoreHost");
    G.Branch(G.Not(G.Get("PeerComplete")));
    G.Branch(G.Not(G.Sys("IsStandalone")));
    G.Set("PeerComplete", G.Op("EqualEqual_IntInt", G.Get("PeerSamples"), PacketCount));
    Store(G, Slot + TEXT("Host"), TEXT("DRG_PEER_HOST "));
    G.CustomEvent("StoreClient");
    Store(G, Slot + TEXT("Client"), TEXT("DRG_PEER_CLIENT "));
    if (!G.Compile()) return false;

    G.Event("ReceiveBeginPlay");
    Pin Record = G.Call(Game::StaticClass(), "CreateSaveGameObject", {{"SaveGameClass", RecordClass}});
    G.Set("PeerRecord", G.CastTo(RecordClass, Record));
    G.Branch(G.Valid(G.Get("PeerRecord")));
    auto Role = [&](FName Getter) {
        return G.Call(Math::StaticClass(), "Conv_ByteToInt", {{"InByte", G.Call(AActor::StaticClass(), Getter)}});
    };
    WriteField(G, G.Get("PeerRecord"), "PeerLocalRole", Role("GetLocalRole"));
    WriteField(G, G.Get("PeerRecord"), "PeerRemoteRole", Role("GetRemoteRole"));
    Pin Client = G.Branch(G.Sys("IsServer"));
    Publish(G);
    G.Resume(Client);
    Receive(G);
    if (!G.Compile()) return false;
    auto* Defaults = G.BP->GeneratedClass->GetDefaultObject<AActor>();
    // SetReplicates is for initialized instances, not the Blueprint CDO.
    FindFieldChecked<FBoolProperty>(AActor::StaticClass(), "bReplicates")->SetPropertyValue_InContainer(Defaults, true);
    Defaults->bAlwaysRelevant = true;
    Defaults->NetUpdateFrequency = 5.f;
    return true;
}

static bool Generate(const FString& EntryPath, const FString& BeaconPath, const FString& RecordPath, const FString& Slot)
{
    if (!CanCreatePackage(EntryPath) || !CanCreatePackage(BeaconPath) || !CanCreatePackage(RecordPath)) return false;
    Flow Record(RecordPath, USaveGame::StaticClass());
    Record.Field("PeerSide", K2::PC_String);
    Record.Field("PeerLocalRole", K2::PC_Int);
    Record.Field("PeerRemoteRole", K2::PC_Int);
    Record.Field("PeerPackets", K2::PC_String);
    if (!Record.Compile()) return false;
    Flow Beacon(BeaconPath);
    if (!BeaconGraph(Beacon, Record.BP->GeneratedClass, Slot)) return false;
    Flow Entry(EntryPath);
    Entry.Event("ReceiveBeginPlay");
    Entry.Branch(Entry.Sys("IsServer"));
    UClass* Type = Beacon.BP->GeneratedClass;
    Entry.Branch(Entry.Not(Entry.Valid(Entry.Call(Game::StaticClass(), "GetActorOfClass", {{"ActorClass", Type}}))));
    Entry.Spawn(Type, Entry.Call(AActor::StaticClass(), "GetTransform"));
    return Entry.Compile() && Save(Record.BP) && Save(Beacon.BP) && Save(Entry.BP);
}

static UBlueprint* LoadBlueprint(const FString& Path, UClass* Parent)
{
    FString Object = Path + TEXT(".") + FPackageName::GetLongPackageAssetName(Path);
    auto* BP = LoadObject<UBlueprint>(nullptr, *Object);
    return BP && BP->GeneratedClass && BP->ParentClass == Parent && BP->Status != BS_Error ? BP : nullptr;
}

static bool Harness(const FString& Root, const FString& EntryPath)
{
    FString ControllerPath = Root + TEXT("BP_PeerController");
    FString ModePath = Root + TEXT("BP_PeerMode");
    auto* Entry = LoadBlueprint(EntryPath, AActor::StaticClass());
    if (!Entry || !CanCreatePackage(ControllerPath) || !CanCreatePackage(ModePath)) return false;
    Flow Controller(ControllerPath, APlayerController::StaticClass());
    Controller.Event("ReceiveBeginPlay");
    Controller.Branch(Controller.Call(AController::StaticClass(), "IsLocalController"));
    Controller.Spawn(Entry->GeneratedClass.Get(), Controller.Call(AActor::StaticClass(), "GetTransform"));
    if (!Controller.Compile()) return false;
    Flow Mode(ModePath, AGameModeBase::StaticClass());
    if (!Mode.Compile()) return false;
    Mode.BP->GeneratedClass->GetDefaultObject<AGameModeBase>()->PlayerControllerClass = Controller.BP->GeneratedClass;
    return Save(Controller.BP) && Save(Mode.BP);
}

static bool HasScript(UBlueprint* BP, FName Name)
{
    UFunction* Function = BP->GeneratedClass->FindFunctionByName(Name);
    return Function && Function->Script.Num() > 0;
}

static bool CheckSlots(UBlueprint* BP, const FString& Slot)
{
    auto* Graph = FBlueprintEditorUtils::FindEventGraph(BP);
    if (!Graph) return false;
    TSet<FString> Slots;
    for (auto* Node : Graph->Nodes)
    {
        auto* Call = Cast<UK2Node_CallFunction>(Node);
        if (!Call || Call->GetFunctionName() != "SaveGameToSlot") continue;
        auto* Name = Call->FindPin(FName(TEXT("SlotName")), EGPD_Input);
        auto* Exec = Call->FindPin(K2::PN_Execute, EGPD_Input);
        if (!Name || Name->LinkedTo.Num() || !Exec || Exec->LinkedTo.Num() != 1 || Slots.Contains(Name->DefaultValue)) return false;
        Slots.Add(Name->DefaultValue);
    }
    return Slots.Num() == 2 && Slots.Contains(Slot + TEXT("Host")) && Slots.Contains(Slot + TEXT("Client"));
}

static bool Verify(const FString& EntryPath, const FString& BeaconPath, const FString& RecordPath, const FString& Slot)
{
    auto* Entry = LoadBlueprint(EntryPath, AActor::StaticClass());
    auto* Beacon = LoadBlueprint(BeaconPath, AActor::StaticClass());
    auto* Record = LoadBlueprint(RecordPath, USaveGame::StaticClass());
    if (!Entry || !Beacon || !Record || !HasScript(Entry, "ReceiveBeginPlay") || !HasScript(Beacon, "ReceiveBeginPlay") ||
        !HasScript(Beacon, "StoreHost") || !HasScript(Beacon, "StoreClient") || !CheckSlots(Beacon, Slot)) return false;
    UClass* Type = Beacon->GeneratedClass;
    auto* CDO = Type->GetDefaultObject<AActor>();
    auto* Packet = FindFProperty<FStrProperty>(Type, "PeerPacket");
    auto* State = FindFProperty<FObjectProperty>(Type, "PeerRecord");
    auto* Samples = FindFProperty<FStrProperty>(Record->GeneratedClass, "PeerPackets");
    auto* Side = FindFProperty<FStrProperty>(Record->GeneratedClass, "PeerSide");
    auto* Local = FindFProperty<FIntProperty>(Record->GeneratedClass, "PeerLocalRole");
    auto* Remote = FindFProperty<FIntProperty>(Record->GeneratedClass, "PeerRemoteRole");
    if (!CDO->GetIsReplicated() || !CDO->bAlwaysRelevant || CDO->bOnlyRelevantToOwner || !Packet ||
        !Packet->HasAnyPropertyFlags(CPF_Net) || !State || State->HasAnyPropertyFlags(CPF_Net) ||
        State->PropertyClass != Record->GeneratedClass || !Samples || !Side || !Local || !Remote) return false;

    // Exercise the serialized host loop without a net driver. StoreHost skips
    // standalone worlds, so verification does not touch either player's slot.
    FEditorScriptExecutionGuard Guard;
    auto* Instance = NewObject<UGameInstance>(GEngine);
    Instance->InitializeStandalone(TEXT("DRGPeerCheck"));
    auto* World = Instance->GetWorld();
    if (!World || World->GetNetMode() != NM_Standalone) return false;
    auto* Actor = World->SpawnActor<AActor>(Entry->GeneratedClass);
    if (!Actor) return false;
    Actor->ProcessEvent(Actor->FindFunctionChecked(TEXT("ReceiveBeginPlay")), nullptr);
    auto* Probe = Game::GetActorOfClass(World, Type);
    if (!Probe || !Probe->GetIsReplicated() || Probe->GetRemoteRole() != ROLE_SimulatedProxy) return false;
    Probe->ProcessEvent(Probe->FindFunctionChecked(TEXT("ReceiveBeginPlay")), nullptr);
    auto* Data = State->GetObjectPropertyValue_InContainer(Probe);
    if (!Data || Side->GetPropertyValue_InContainer(Data) != TEXT("Host") ||
        Local->GetPropertyValue_InContainer(Data) != ROLE_Authority || Remote->GetPropertyValue_InContainer(Data) != ROLE_SimulatedProxy) return false;
    FString Session, Expected;
    TSet<FGuid> Values;
    auto& Actions = World->GetLatentActionManager();
    for (int32 Index = 1; Index <= PacketCount + 1; ++Index)
    {
        Actions.BeginFrame();
        Actions.ProcessLatentActions(Probe, 1.1f);
        const FString Current = Packet->GetPropertyValue_InContainer(Probe);
        if (Current.Len() != PacketLength || Actions.GetNumActionsForObject(Probe) != 1) return false;
        if (Index <= PacketCount)
        {
            if (Index == 1) Session = Current.Left(32);
            FGuid Id, Random;
            if (!FGuid::ParseExact(Session, EGuidFormats::Digits, Id) || !Id.IsValid() ||
                !Current.StartsWith(FString::Printf(TEXT("%s:%d:"), *Session, Index)) || !Current.EndsWith(TEXT(";")) ||
                !FGuid::ParseExact(Current.Mid(35, 32), EGuidFormats::Digits, Random) || !Random.IsValid() || Values.Contains(Random)) return false;
            Values.Add(Random);
            Expected += Current;
        }
        else if (Current != Expected.Left(PacketLength)) return false;
        if (Samples->GetPropertyValue_InContainer(Data) != Expected) return false;
    }
    return true;
}
}

int32 UDRGPeerCommandlet::Main(const FString& Params)
{
    using namespace DRGPeer;
    FString Id, Entry;
    bool bVerify = FParse::Param(*Params, TEXT("Verify"));
    bool bHarness = FParse::Param(*Params, TEXT("Harness"));
    if (!FParse::Value(*Params, TEXT("ModId="), Id) || !ValidId(Id) || !FParse::Value(*Params, TEXT("Entry="), Entry) ||
        (!Entry.Equals(TEXT("InitCave"), ESearchCase::CaseSensitive) && !Entry.Equals(TEXT("InitSpacerig"), ESearchCase::CaseSensitive)) ||
        (bHarness && bVerify))
    {
        UE_LOG(LogDRGPeer, Error, TEXT("Expected -ModId=[A-Za-z][A-Za-z0-9_]{0,39} -Entry=InitCave|InitSpacerig [-Verify|-Harness]"));
        return 1;
    }
    FFindInBlueprintSearchManager::Get();
    const FString Root = TEXT("/Game/") + Id + TEXT("/");
    const FString Beacon = Root + TEXT("BP_PeerBeacon");
    const FString Record = Root + TEXT("SG_PeerRecord");
    const FString Slot = TEXT("DRGPeer_") + Id + TEXT("_");
    const bool Success = bHarness ? Harness(Root, Root + Entry) : bVerify ? Verify(Root + Entry, Beacon, Record, Slot)
        : Generate(Root + Entry, Beacon, Record, Slot);
    if (!Success)
    {
        UE_LOG(LogDRGPeer, Error, TEXT("Peer probe %s failed for %s"), bHarness ? TEXT("harness") : bVerify ? TEXT("verification") : TEXT("generation"), *Id);
        return 1;
    }
    UE_LOG(LogDRGPeer, Display, TEXT("%s %s/%s"), bHarness ? TEXT("DRG_PEER_HARNESS_OK") : TEXT("DRG_PEER_OK"), *Id, *Entry);
    return 0;
}
