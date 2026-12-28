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
    void CustomEvent(FName Name);
    void Invoke(FName Name);
    Pin ArrayAt(Pin Array, Value Index);
    Pin ArrayLength(Pin Array);
    UK2Node_CustomEvent* Callback(const FString& Name, UFunction* Signature);
    UK2Node_CustomEvent* Bind(Pin Target, UClass* Type, FName Name, const FString& CallbackName);
    Pin Branch(Pin Condition);
    void Resume(Pin From) { Out = From; }
    Pin Self();
    Pin Get(FName Name);
    void Set(FName Name, Value From);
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
};
}
