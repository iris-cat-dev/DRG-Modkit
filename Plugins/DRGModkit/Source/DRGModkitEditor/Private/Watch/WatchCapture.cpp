#include "Watch.h"
#include "ModHub/DRGHub.h"
#include "GameFramework/SaveGame.h"
#include "K2Node_CallArrayFunction.h"
#include "Kismet/KismetArrayLibrary.h"
#include "Kismet/KismetStringLibrary.h"
#include "UObject/EnumProperty.h"

namespace DRGWatch
{
using namespace DRGModkit;

static FName ColumnType(FProperty* Property)
{
    if (Property->ArrayDim != 1) return NAME_None;
    if (Property->IsA<FBoolProperty>()) return K2::PC_Boolean;
    if (Property->IsA<FIntProperty>()) return K2::PC_Int;
    if (Property->IsA<FInt64Property>()) return K2::PC_Int64;
    if (Property->IsA<FFloatProperty>()) return K2::PC_Float;
    if (auto* Byte = CastField<FByteProperty>(Property)) return Byte->Enum ? K2::PC_Int : K2::PC_Byte;
    if (auto* Enum = CastField<FEnumProperty>(Property))
        return Enum->GetUnderlyingProperty()->IsA<FByteProperty>() ? K2::PC_Int : NAME_None;
    // Keep bounded names, never live object references or arbitrarily long strings.
    if (Property->IsA<FNameProperty>() || (Property->IsA<FObjectProperty>() && !Property->IsA<FClassProperty>()))
        return K2::PC_String;
    return NAME_None;
}

void DescribeCapture(Recipe& Mod)
{
    // Signature: member type followed by name:type in declaration order. A !type
    // entry explicitly accounts for a parameter with no corresponding array.
    Mod.Signature = Mod.Scalar->GetID().ToString();
    for (TFieldIterator<FProperty> It(Mod.Event->SignatureFunction); It && It->HasAnyPropertyFlags(CPF_Parm); ++It)
    {
        FProperty* Property = *It;
        const bool OutputOnly = Property->HasAnyPropertyFlags(CPF_OutParm) &&
            !Property->HasAnyPropertyFlags(CPF_ReferenceParm);
        const FName Category = OutputOnly ? NAME_None : ColumnType(Property);
        const FName Name(*FString::Printf(TEXT("WatchArg%d"), Mod.Arguments.Num()));
        Mod.Arguments.Add(Argument{Property, Name, Category});
        FString Type = Property->GetID().ToString();
        if (Category.IsNone())
        {
            Type = TEXT("!") + Property->GetCPPType();
            UE_LOG(LogTemp, Display, TEXT("Watch capture: %s.%s (%s) listed as unsupported"),
                *Mod.Event->GetName(), *Property->GetName(), *Property->GetCPPType());
        }
        else if (Category == K2::PC_String) Type = TEXT("StrProperty");
        else if (Category == K2::PC_Int) Type = TEXT("IntProperty");
        Mod.Signature += TEXT(";") + Property->GetName() + TEXT(":") + Type;
    }
}

bool RecordColumns(Flow& Record, const Recipe& Mod)
{
    for (FName Name : {FName("WatchEvent"), FName("WatchClass"), FName("WatchMember"), FName("WatchSignature")})
        Record.Field(Mod.Key(Name), K2::PC_String);
    Record.Field(Mod.Key("WatchTotal"), K2::PC_Int);
    auto Column = [&](FName Name, FName Category)
    {
        FEdGraphPinType Type;
        Type.PinCategory = Category;
        Type.ContainerType = EPinContainerType::Array;
        return FBlueprintEditorUtils::AddMemberVariable(Record.BP, Mod.Key(Name), Type);
    };
    if (!Column("WatchTimes", K2::PC_Float) || !Column("WatchTargets", K2::PC_String) ||
        !Column("WatchValues", ColumnType(Mod.Scalar))) return false;
    for (const auto& Arg : Mod.Arguments)
        if (!Arg.Category.IsNone() && !Column(Arg.Column, Arg.Category)) return false;
    if (!Mod.Prefix.IsEmpty())
    {
        Record.Field(Mod.Key("WatchName"), K2::PC_String);
        if (!Column("WatchSeq", K2::PC_Int)) return false;
    }
    return true;
}

UBlueprint* BuildRecord(const Recipe& Mod)
{
    Flow Record(Mod.RecordPath, USaveGame::StaticClass());
    Record.Field("WatchSide", K2::PC_String);
    if (!RecordColumns(Record, Mod)) return nullptr;
    return Record.Compile() ? Record.BP : nullptr;
}

void CaptureFields(Flow& G, const Recipe& Mod, UClass* RecordClass)
{
    G.Obj("WatchRecord", RecordClass);
    G.Field("WatchSlot", K2::PC_String, nullptr, false, Mod.Slot());
    G.Field("WatchWritten", K2::PC_Int);
    G.Field("WatchSaveTimer", K2::PC_Struct, FTimerHandle::StaticStruct());
    G.CustomEvent("WatchFlush");
    G.Branch(G.Valid(G.Get("WatchRecord")));
    G.Branch(G.Op("NotEqual_IntInt", G.Get("WatchWritten"), G.Get("WatchTotal")));
    DRGHub::WriteField(G, G.Get("WatchRecord"), "WatchTotal", G.Get("WatchTotal"));
    G.Branch(G.Call(Game::StaticClass(), "SaveGameToSlot", {{"SaveGameObject", G.Get("WatchRecord")},
        {"SlotName", G.Get("WatchSlot")}, {"UserIndex", 0}}));
    G.Set("WatchWritten", G.Get("WatchTotal"));
}

void SourceMetadata(Flow& G, const Recipe& Mod)
{
    DRGHub::WriteField(G, G.Get("WatchRecord"), Mod.Key("WatchClass"), Mod.Target->GetPathName());
    DRGHub::WriteField(G, G.Get("WatchRecord"), Mod.Key("WatchEvent"), Mod.Event->GetName());
    DRGHub::WriteField(G, G.Get("WatchRecord"), Mod.Key("WatchMember"), Mod.Member.ToString());
    DRGHub::WriteField(G, G.Get("WatchRecord"), Mod.Key("WatchSignature"), Mod.Signature);
    if (!Mod.Prefix.IsEmpty()) DRGHub::WriteField(G, G.Get("WatchRecord"), Mod.Key("WatchName"), Mod.Alias);
}

void StartCapture(Flow& G, const Recipe& Mod, UClass* RecordClass)
{
    Pin Record = G.Call(Game::StaticClass(), "CreateSaveGameObject", {{"SaveGameClass", RecordClass}});
    G.Set("WatchRecord", G.CastTo(RecordClass, Record));
    G.Branch(G.Valid(G.Get("WatchRecord")));
    Pin Network = G.Call(Math::StaticClass(), "SelectString", {{"A", "Host"}, {"B", "Client"}, {"bPickA", G.Sys("IsServer")}});
    Pin Side = G.Call(Math::StaticClass(), "SelectString", {{"A", "Standalone"}, {"B", Network}, {"bPickA", G.Sys("IsStandalone")}});
    DRGHub::WriteField(G, G.Get("WatchRecord"), "WatchSide", Side);
    if (Mod.Prefix.IsEmpty()) SourceMetadata(G, Mod);
    G.Set("WatchSaveTimer", G.Sys("K2_SetTimer", {{"Object", G.Self()}, {"FunctionName", "WatchFlush"},
        {"Time", SavePeriod}, {"bLooping", "true"}}));
}

void CaptureEvent(Flow& G, const Recipe& Mod, UK2Node_CustomEvent* Callback, Pin Reading)
{
    // WatchTotal is still the previous count. One in-place write per column;
    // no growing transcript, per-event save or lossy float/string conversion.
    G.Branch(G.Valid(G.Get(Mod.Key("WatchTarget"))));
    G.Branch(G.Op("Less_IntInt", G.Get("WatchTotal"), MAX_int32));
    Pin Index = G.Op("Percent_IntInt", G.Get(Mod.Key("WatchTotal")), Capacity);
    auto Store = [&](FName Name, Pin Item)
    {
        auto* Node = G.New<UK2Node_CallArrayFunction>();
        Node->SetFromFunction(UKismetArrayLibrary::StaticClass()->FindFunctionByName("Array_Set"));
        Node->AllocateDefaultPins();
        Wire(DRGHub::ReadField(G, G.Get("WatchRecord"), Mod.Key(Name)), Node->GetTargetArrayPin());
        Wire(Index, Port(Node, "Index"));
        Wire(Item, Port(Node, "Item"));
        Value("true").Apply(Port(Node, "bSizeToFit"));
        G.Step(Node);
    };
    Store("WatchTimes", G.Time());
    Store("WatchTargets", G.Sys("GetObjectName", {{"Object", G.Get(Mod.Key("WatchTarget"))}}));
    Store("WatchValues", Reading);
    for (const auto& Arg : Mod.Arguments)
    {
        if (Arg.Category.IsNone()) continue;
        Pin Param = Port(Callback, Arg.Property->GetFName(), EGPD_Output);
        if (Arg.Property->IsA<FObjectProperty>()) Param = G.Sys("GetObjectName", {{"Object", Param}});
        else if (Arg.Property->IsA<FNameProperty>()) Param = G.Call(UKismetStringLibrary::StaticClass(), "Conv_NameToString", {{"InName", Param}});
        else if (Arg.Category == K2::PC_Int && !Arg.Property->IsA<FIntProperty>())
            Param = G.Call(Math::StaticClass(), "Conv_ByteToInt", {{"InByte", Param}});
        Store(Arg.Column, Param);
    }
    if (!Mod.Prefix.IsEmpty())
    {
        Store("WatchSeq", G.Op("Add_IntInt", G.Get("WatchTotal"), 1));
        FName Count = Mod.Key("WatchTotal");
        G.Set(Count, G.Op("Add_IntInt", G.Get(Count), 1));
        DRGHub::WriteField(G, G.Get("WatchRecord"), Count, G.Get(Count));
    }
}

void EndCapture(Flow& G)
{
    G.Sys("K2_ClearAndInvalidateTimerHandle", {{"Handle", G.Get("WatchSaveTimer")}});
    G.Invoke("WatchFlush");
    G.Set("WatchRecord", "None");
}
}
