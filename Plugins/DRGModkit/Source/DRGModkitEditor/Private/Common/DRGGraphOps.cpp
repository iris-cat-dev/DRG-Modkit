#include "DRGGraph.h"
#include "K2Node_BreakStruct.h"
#include "K2Node_EnumEquality.h"
#include "K2Node_ExecutionSequence.h"
#include "K2Node_RemoveDelegate.h"
#include "Kismet/BlueprintMapLibrary.h"
#include "Kismet/KismetStringLibrary.h"
#include "Kismet/KismetTextLibrary.h"

namespace DRGModkit
{
Pin Flow::Read(Pin Target, FName Member)
{
    auto* Node = New<UK2Node_VariableGet>();
    Node->VariableReference.SetExternalMember(Member, CastChecked<UClass>(Target->PinType.PinSubCategoryObject.Get()));
    Node->AllocateDefaultPins();
    Wire(Target, Port(Node, K2::PN_Self));
    return Port(Node, Member, EGPD_Output);
}

void Flow::Write(Pin Target, FName Member, Value Data)
{
    auto* Node = New<UK2Node_VariableSet>();
    Node->VariableReference.SetExternalMember(Member, CastChecked<UClass>(Target->PinType.PinSubCategoryObject.Get()));
    Node->AllocateDefaultPins();
    Wire(Target, Port(Node, K2::PN_Self));
    Data.Apply(Port(Node, Member));
    Step(Node);
}

// TargetMap must be wired first: UE 4.27 infers both wildcard types from its connection.
void Flow::MapAdd(Pin Map, Value Key, Value Item)
{
    Call(UBlueprintMapLibrary::StaticClass(), "Map_Add", {{"TargetMap", Map}, {"Key", MoveTemp(Key)}, {"Value", MoveTemp(Item)}});
}

Pin Flow::MapFind(Pin Map, Value Key, Pin* Found)
{
    Pin Result = Call(UBlueprintMapLibrary::StaticClass(), "Map_Find", {{"TargetMap", Map}, {"Key", MoveTemp(Key)}});
    if (Found) *Found = Result;
    return Port(Result->GetOwningNode(), "Value", EGPD_Output);
}

Pin Flow::MapRemove(Pin Map, Value Key)
{
    return Call(UBlueprintMapLibrary::StaticClass(), "Map_Remove", {{"TargetMap", Map}, {"Key", MoveTemp(Key)}});
}

void Flow::MapClear(Pin Map)
{
    Call(UBlueprintMapLibrary::StaticClass(), "Map_Clear", {{"TargetMap", Map}});
}

Pin Flow::Concat(Value A, Value B)
{
    return Call(UKismetStringLibrary::StaticClass(), "Concat_StrStr", {{"A", MoveTemp(A)}, {"B", MoveTemp(B)}});
}

Pin Flow::ToText(Value InString)
{
    return Call(UKismetTextLibrary::StaticClass(), "Conv_StringToText", {{"InString", MoveTemp(InString)}});
}

Pin Flow::ToString(Pin Input)
{
    const FName Category = Input->PinType.PinCategory;
    if (Category == K2::PC_String) return Input;
    if (Category == K2::PC_Text) return Call(UKismetTextLibrary::StaticClass(), "Conv_TextToString", {{"InText", Input}});
    UClass* Strings = UKismetStringLibrary::StaticClass();
    if (Category == K2::PC_Int) return Call(Strings, "Conv_IntToString", {{"InInt", Input}});
    if (Category == K2::PC_Float) return Call(Strings, "Conv_FloatToString", {{"InFloat", Input}});
    UE_LOG(LogTemp, Fatal, TEXT("Flow::ToString does not accept %s"), *Category.ToString());
    return nullptr;
}

UEdGraphNode* Flow::BreakStruct(Pin Data)
{
    auto* Node = New<UK2Node_BreakStruct>();
    Node->StructType = CastChecked<UScriptStruct>(Data->PinType.PinSubCategoryObject.Get());
    Node->AllocateDefaultPins();
    Wire(Data, Port(Node, Node->StructType->GetFName()));
    return Node;
}

Pin Flow::EnumEqual(Pin Input, Value Other)
{
    auto* Node = New<UK2Node_EnumEquality>();
    Node->AllocateDefaultPins();
    Wire(Input, Node->GetInput1Pin());
    Other.Apply(Node->GetInput2Pin());
    return Node->GetReturnValuePin();
}

void Flow::Listen(FName Field, FName Delegate, const TCHAR* Callback, TFunctionRef<void(UK2Node_CustomEvent*)> Body)
{
    Pin Target = Get(Field);
    auto* Event = Bind(Target, CastChecked<UClass>(Target->PinType.PinSubCategoryObject.Get()), Delegate, Callback);
    Listeners.Add({Field, Delegate, Event});
    TGuardValue<Pin> Restore(Out, Port(Event, K2::PN_Then, EGPD_Output));
    Body(Event);
}

void Flow::UnlistenAll()
{
    if (!Listeners.Num()) return;
    // Each invalid target skips just its own removal; the last sequence output continues the caller.
    auto* Sequence = New<UK2Node_ExecutionSequence>();
    Sequence->AllocateDefaultPins();
    Wire(Out, Port(Sequence, K2::PN_Execute));
    int32 Index = 0;
    for (const auto& Item : Listeners)
    {
        if (Index) Sequence->AddInputPin();
        Resume(Sequence->GetThenPinGivenIndex(Index++));
        Pin Target = Get(Item.Field);
        Branch(Valid(Target));
        auto* Type = CastChecked<UClass>(Target->PinType.PinSubCategoryObject.Get());
        auto* Remove = New<UK2Node_RemoveDelegate>();
        Remove->SetFromProperty(FindFieldChecked<FMulticastDelegateProperty>(Type, Item.Delegate), false, Type);
        Remove->AllocateDefaultPins();
        Wire(Target, Port(Remove, K2::PN_Self));
        Wire(Port(Item.Event, UK2Node_Event::DelegateOutputName, EGPD_Output), Remove->GetDelegatePin());
        Step(Remove);
    }
    Resume(Sequence->GetThenPinGivenIndex(Index));
}

void Flow::StartTimer(FName HandleField, FName EventName, float Period)
{
    Set(HandleField, Sys("K2_SetTimer", {{"Object", Self()}, {"FunctionName", EventName.ToString()}, {"Time", Period}, {"bLooping", "true"}}));
}

void Flow::StopTimer(FName HandleField)
{
    Sys("K2_ClearAndInvalidateTimerHandle", {{"Handle", Get(HandleField)}});
}
}
