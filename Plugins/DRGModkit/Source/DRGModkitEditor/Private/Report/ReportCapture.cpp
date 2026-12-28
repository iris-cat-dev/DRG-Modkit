#include "Report/Report.h"
#include "Common/DRGSessionData.h"

namespace DRGReport
{
UObject* CreateData(const Recipe& Mod)
{
    const FString Root = TEXT("/Game/") + Mod.Id + TEXT("/");
    return DRGSessionData::Create(Root + TEXT("BP_ReportData"), Root + TEXT("DA_ReportData"), [&](Flow& Data)
    {
        Data.ArrayField("PlayerIds", K2::PC_Int);
        Data.ArrayField("PlayerNames", K2::PC_String);
        for (const Row& Line : Mod.Rows)
        {
            Data.ArrayField(Line.Values, K2::PC_Float);
            Data.Field(Line.Total, K2::PC_Float);
        }
    });
}

// Absolute counters, not increments. A replicated update, reordered array, or reconnect
// with the same id replaces its row. A missing component must not erase a previous reading.
static void SamplePlayer(const Recipe& Mod, Flow& G)
{
    G.CustomEvent("SamplePlayer");
    Pin Player = G.Get("SampleState");
    G.Branch(G.Valid(Player));
    G.Branch(G.Not(G.Method(Player, "IsOnlyASpectator")));
    Pin Id = G.Read(Player, "PlayerId");
    G.Branch(G.Op("GreaterEqual_IntInt", Id, 0));
    Pin Stats = G.Read(Player, "PlayerStatsComponent");
    G.Branch(G.Valid(Stats));
    Pin Data = G.Get("ReportData");
    Pin Ids = G.Read(Data, "PlayerIds");
    G.Set("SampleSlot", G.ArrayFind(Ids, Id));
    Pin Slot = G.Get("SampleSlot");
    Pin Existing = G.Branch(G.Op("Less_IntInt", Slot, 0));
    G.Set("SampleSlot", G.ArrayAdd(Ids, Id));
    G.ArrayAdd(G.Read(Data, "PlayerNames"), TEXT(""));
    for (const Row& Line : Mod.Rows) G.ArrayAdd(G.Read(Data, Line.Values), 0.f);
    G.ArraySet(G.Read(Data, "PlayerNames"), Slot, G.Method(Player, "GetPlayerName"));
    Wire(Existing, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    for (const Row& Line : Mod.Rows)
    {
        Pin ValueNow = G.Read(Stats, Line.Member);
        if (!Line.Fractional) ValueNow = G.Call(Math::StaticClass(), "Conv_IntToFloat", {{"InInt", ValueNow}});
        Pin Values = G.Read(Data, Line.Values);
        Pin Delta = G.Op("Subtract_FloatFloat", ValueNow, G.ArrayAt(Values, Slot));
        G.Write(Data, Line.Total, G.Op("Add_FloatFloat", G.Read(Data, Line.Total), Delta));
        G.ArraySet(Values, Slot, ValueNow);
    }
}

static void SampleTeam(Flow& G)
{
    G.CustomEvent("SampleTeam");
    G.Branch(G.Not(G.Get("Sealed")));
    Pin Round = G.Get("SampleRound");
    G.Branch(G.Valid(Round));
    Pin Active = G.Branch(G.Read(Round, "missionAborted"));
    G.Set("Sealed", "true");
    DRGSessionData::Discard(G, "ReportData");
    G.Set("ReportData", "None");
    G.Resume(Active);
    Pin Players = G.Read(Round, "PlayerArray");
    G.Set("SampleCursor", 0);
    Pin Index = G.Get("SampleCursor");
    Pin End = G.Branch(G.Op("Less_IntInt", Index, G.ArrayLength(Players)));
    Pin Loop = Port(G.Out->GetOwningNode(), K2::PN_Execute);
    G.Set("SampleState", G.CastTo(FSD(TEXT("FSDPlayerState")), G.ArrayAt(Players, Index)));
    G.Invoke("SamplePlayer");
    G.Set("SampleCursor", G.Op("Add_IntInt", Index, 1));
    Wire(G.Out, Loop);
    G.Resume(End);
    G.Set("SampleState", "None");
}

bool CaptureGraph(const Recipe& Mod, Flow& G)
{
    G.Obj("SampleRound", FSD(TEXT("FSDGameState")));
    G.Obj("SampleState", FSD(TEXT("FSDPlayerState")));
    G.Field("SampleCursor", K2::PC_Int);
    G.Field("SampleSlot", K2::PC_Int);
    G.Field("Sealed", K2::PC_Boolean);
    if (!G.Compile()) return false;
    SamplePlayer(Mod, G);
    if (!G.Compile()) return false;
    SampleTeam(G);
    if (!G.Compile()) return false;
    G.CustomEvent("TrackRound");
    G.Branch(G.Not(G.Get("Sealed")));
    Pin Round = G.CastTo(FSD(TEXT("FSDGameState")), G.Call(Game::StaticClass(), "GetGameState"));
    G.Branch(G.Valid(Round));
    // A different game state is a different match. Never merge its counters with this one.
    Pin Ready = G.Branch(G.Not(G.Valid(G.Get("SampleRound"))));
    G.Set("SampleRound", Round);
    G.Listen("SampleRound", "OnMatchEnded", TEXT("MatchComplete"), [&](UK2Node_CustomEvent*)
    {
        G.Invoke("SampleTeam");
        G.Set("Sealed", "true");
    });
    G.Branch(G.Op("EqualEqual_ObjectObject", Round, G.Get("SampleRound")));
    Wire(Ready, Port(G.Out->GetOwningNode(), K2::PN_Execute));
    G.Invoke("SampleTeam");
    return G.Compile();
}
}
