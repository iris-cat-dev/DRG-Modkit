#pragma once

#include "CoreMinimal.h"
#include "EdGraphSchema_K2.h"
#include "Engine/Blueprint.h"
#include "Engine/BlueprintGeneratedClass.h"
#include "GameFramework/Actor.h"
#include "K2Node_CustomEvent.h"
#include "K2Node_CallFunction.h"
#include "K2Node_Event.h"
#include "K2Node_IfThenElse.h"
#include "K2Node_VariableGet.h"
#include "K2Node_VariableSet.h"
#include "Kismet/GameplayStatics.h"
#include "Kismet/KismetMathLibrary.h"
#include "Kismet/KismetSystemLibrary.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "Kismet2/KismetEditorUtilities.h"

namespace DRGModkit
{
using Pin = UEdGraphPin*;
using K2 = UEdGraphSchema_K2;
using Math = UKismetMathLibrary;
using System = UKismetSystemLibrary;
using Game = UGameplayStatics;

UClass* FSD(const TCHAR* Name);
FString RecipePath(const FString& Id);
// Use full package names (/Game/<mod>/<asset>), not object paths or filenames.
bool CanCreatePackage(const FString& Path);
bool CompileBlueprint(UBlueprint* BP);
bool Save(UObject* Object);
Pin Port(UEdGraphNode* Node, FName Name, EEdGraphPinDirection Direction = EGPD_Input);
void Wire(Pin Output, Pin Input);
// Compile and exercise an unpublished graph in a script-enabled test world.
bool CheckGraphOps(UWorld* World);

struct Value
{
    Pin Link = nullptr;
    UObject* Asset = nullptr;
    FString Literal;
    Value(Pin From) : Link(From) {}
    Value(UObject* Object) : Asset(Object) {}
    Value(const char* Text) : Literal(Text) {}
    Value(const TCHAR* Text) : Literal(Text) {}
    Value(const FString& Text) : Literal(Text) {}
    Value(int32 N) : Literal(FString::FromInt(N)) {}
    Value(float Number) : Literal(FString::SanitizeFloat(Number)) {}
    void Apply(Pin To) const;
};
struct Input { FName Name; Value Source; };
using Args = std::initializer_list<Input>;
struct EventParam { FName Name, Category; UObject* Type = nullptr; };

// A Flow is a cursor on one execution wire. Pure expressions do not advance it.
struct Flow
{
    UBlueprint* BP;
    UEdGraph* Graph;
    Pin Out = nullptr;
    explicit Flow(const FString& Path, UClass* Parent = AActor::StaticClass());
    explicit Flow(UBlueprint* Existing) : BP(Existing), Graph(FBlueprintEditorUtils::FindEventGraph(BP)) {}
    void Field(FName Name, FName Category, UObject* Type = nullptr, bool Replicated = false, const FString& Default = FString());
    void Obj(FName Name, UClass* Type) { Field(Name, K2::PC_Object, Type); }
    void ArrayField(FName Name, FName Category, UObject* Type = nullptr);
    void MapField(FName Name, FName KeyCategory, FName ValueCategory, UObject* KeyType = nullptr, UObject* ValueType = nullptr);
    bool Compile();
    bool Finish();
    template<class T> T* New()
    {
        T* N = NewObject<T>(Graph);
        N->CreateNewGuid();
        Graph->AddNode(N, false, false);
        return N;
    }
    void Step(UK2Node* Node);
    void Event(FName Name);
    // Wire parameter outputs on the returned event. Compile signatures before Invoke.
    UK2Node_CustomEvent* CustomEvent(FName Name, std::initializer_list<EventParam> Params = {});
    void Invoke(FName Name, Args Inputs = {});
    // Pass a variable pin (not a temporary) to mutating container operations.
    Pin ArrayAt(Pin Array, Value Index);
    Pin ArrayLength(Pin Array);
    Pin ArrayAdd(Pin Array, Value Item);
    Pin ArrayFind(Pin Array, Value Item);
    void ArraySet(Pin Array, Value Index, Value Item, bool Grow = false);
    void ArrayClear(Pin Array);
    void MapAdd(Pin Map, Value Key, Value Item);
    // Pure lookup: returns the value pin, and optionally the success pin via Found.
    Pin MapFind(Pin Map, Value Key, Pin* Found = nullptr);
    Pin MapRemove(Pin Map, Value Key);
    void MapClear(Pin Map);
    UK2Node_CustomEvent* Callback(const FString& Name, UFunction* Signature);
    UK2Node_CustomEvent* Bind(Pin Target, UClass* Type, FName Name, const FString& CallbackName);
    // Listen restores the registration cursor after Body. Emit UnlistenAll before replacing targets.
    void Listen(FName Field, FName Delegate, const TCHAR* Callback, TFunctionRef<void(UK2Node_CustomEvent*)> Body);
    void UnlistenAll();
    // Loop on a parameterless event; StopTimer clears and invalidates the FTimerHandle field.
    void StartTimer(FName HandleField, FName EventName, float Period);
    void StopTimer(FName HandleField);
    Pin Branch(Pin Condition);
    void Resume(Pin From) { Out = From; }
    Pin Self();
    Pin Get(FName Name);
    void Set(FName Name, Value From);
    Pin Read(Pin Target, FName Member);
    void Write(Pin Target, FName Member, Value Data);
    Pin Concat(Value A, Value B);
    Pin ToText(Value InString);
    Pin ToString(Pin Input);
    UEdGraphNode* BreakStruct(Pin Data);
    Pin EnumEqual(Pin Input, Value Other);
    Pin CastTo(UClass* Type, Pin Source);
    Pin Call(UClass* Class, FName Name, Args Inputs = {}, Pin Target = nullptr);
    Pin Method(Pin Target, FName Name, Args Inputs = {});
    Pin Sys(FName Name, Args Inputs = {}) { return Call(System::StaticClass(), Name, Inputs); }
    Pin Op(FName Name, Value A, Value B) { return Call(Math::StaticClass(), Name, {{"A", A}, {"B", B}}); }
    Pin Not(Pin A) { return Call(Math::StaticClass(), "Not_PreBool", {{"A", A}}); }
    Pin Valid(Pin P) { return Sys("IsValid", {{"Object", P}}); }
    Pin Time() { return Call(Game::StaticClass(), "GetTimeSeconds"); }
    Pin Component(Pin Actor, UClass* Type);
    Pin Spawn(Value Class, Pin Transform, Pin Owner = nullptr);

private:
    struct Listener { FName Field, Delegate; UK2Node_CustomEvent* Event; };
    TArray<Listener> Listeners;
};
}
