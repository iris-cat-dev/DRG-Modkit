#include "DRGGraph.h"
#include "AssetRegistryModule.h"
#include "K2Node_AddDelegate.h"
#include "K2Node_CallArrayFunction.h"
#include "Kismet/KismetArrayLibrary.h"
#include "K2Node_InputKey.h"
#include "K2Node_DynamicCast.h"
#include "K2Node_Self.h"
#include "K2Node_SpawnActorFromClass.h"
#include "Misc/PackageName.h"
#include "Misc/Paths.h"
#include "UObject/Package.h"

DEFINE_LOG_CATEGORY_STATIC(LogDRGGraph, Log, All);

namespace DRGModkit
{
UClass* FSD(const TCHAR* Name)
{
    return FindObjectChecked<UClass>(nullptr, *(FString(TEXT("/Script/FSD.")) + Name));
}

FString RecipePath(const FString& Id)
{
    // Only standalone author projects have a Project.json beside FSD.uproject.
    const FString Root = FPaths::ProjectDir();
    const TCHAR* Folder = FPaths::FileExists(Root / TEXT("Project.json")) ? TEXT("Mods") : TEXT("Examples/Mods");
    return Root / Folder / (Id + TEXT(".json"));
}

bool CanCreatePackage(const FString& Path)
{
    if (!Path.StartsWith(TEXT("/Game/")) || !FPackageName::IsValidLongPackageName(Path))
    {
        UE_LOG(LogDRGGraph, Error, TEXT("Expected a /Game/ package name, got '%s'"), *Path);
        return false;
    }
    if (FindPackage(nullptr, *Path) || FPackageName::DoesPackageExist(Path))
    {
        UE_LOG(LogDRGGraph, Error, TEXT("Will not replace existing package: %s"), *Path);
        return false;
    }
    return true;
}

bool CompileBlueprint(UBlueprint* BP)
{
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
    FKismetEditorUtilities::CompileBlueprint(BP, EBlueprintCompileOptions::SkipGarbageCollection);
    if (!BP->GeneratedClass || BP->Status == BS_Error)
    {
        UE_LOG(LogDRGGraph, Error, TEXT("Blueprint compilation failed: %s"), *BP->GetPathName());
        return false;
    }
    return true;
}

bool Save(UObject* Object)
{
    UPackage* Package = Object->GetOutermost();
    const FString Path = Package->GetName();
    if (!Path.StartsWith(TEXT("/Game/")) || FPackageName::DoesPackageExist(Path))
    {
        UE_LOG(LogDRGGraph, Error, TEXT("Save only accepts new /Game/ assets: %s"), *Path);
        return false;
    }
    Package->MarkPackageDirty();
    FAssetRegistryModule::AssetCreated(Object);
    const FString File = FPackageName::LongPackageNameToFilename(Path, FPackageName::GetAssetPackageExtension());
    if (!UPackage::SavePackage(Package, Object, RF_Public | RF_Standalone, *File, GError, nullptr, false, true))
    {
        UE_LOG(LogDRGGraph, Error, TEXT("Cannot save %s"), *File);
        return false;
    }
    return true;
}

Pin Port(UEdGraphNode* Node, FName Name, EEdGraphPinDirection Direction)
{
    Pin P = Node->FindPin(Name, Direction);
    if (!P)
    {
        FString List;
        for (auto* Q : Node->Pins) List += TEXT(" ") + Q->PinName.ToString();
        UE_LOG(LogDRGGraph, Fatal, TEXT("No %s on %s (%s)"), *Name.ToString(), *Node->GetNodeTitle(ENodeTitleType::ListView).ToString(), *List);
    }
    return P;
}

void Wire(Pin Output, Pin Input)
{
    if (!Output || !Input || !GetDefault<K2>()->TryCreateConnection(Output, Input))
        UE_LOG(LogDRGGraph, Fatal, TEXT("Incompatible pins %s -> %s"), Output ? *Output->GetDisplayName().ToString() : TEXT("null"), Input ? *Input->GetDisplayName().ToString() : TEXT("null"));
}

void Value::Apply(Pin To) const
{
    if (Link) Wire(Link, To);
    else if (Asset) GetDefault<K2>()->TrySetDefaultObject(*To, Asset);
    else GetDefault<K2>()->TrySetDefaultValue(*To, Literal);
}

Flow::Flow(const FString& Path, UClass* Parent)
{
    if (!CanCreatePackage(Path))
        UE_LOG(LogDRGGraph, Fatal, TEXT("Cannot start a new graph in %s"), *Path);
    UPackage* Package = CreatePackage(*Path);
    BP = FKismetEditorUtilities::CreateBlueprint(Parent, Package, *FPackageName::GetLongPackageAssetName(Path),
        BPTYPE_Normal, UBlueprint::StaticClass(), UBlueprintGeneratedClass::StaticClass());
    Graph = BP ? FBlueprintEditorUtils::FindEventGraph(BP) : nullptr;
    if (!Graph) UE_LOG(LogDRGGraph, Fatal, TEXT("Cannot create event graph: %s"), *Path);
    while (Graph->Nodes.Num()) Graph->Nodes.Last()->DestroyNode();
}

void Flow::Field(FName Name, FName Category, UObject* Type, bool Replicated, const FString& Default)
{
    FEdGraphPinType T;
    T.PinCategory = Category;
    T.PinSubCategoryObject = Type;
    if (!FBlueprintEditorUtils::AddMemberVariable(BP, Name, T, Default))
        UE_LOG(LogDRGGraph, Fatal, TEXT("Cannot add %s"), *Name.ToString());
    auto& V = BP->NewVariables.Last();
    V.Category = FText::FromString(BP->GetName());
    if (Replicated) V.PropertyFlags |= CPF_Net;
}

bool Flow::Compile()
{
    // Keep expressions near the first consuming node. Separate every false path and event.
    TSet<UEdGraphNode*> Placed;
    int32 Lane = 0;
    TFunction<void(UEdGraphNode*, int32, int32&)> Inputs = [&](UEdGraphNode* Node, int32 Column, int32& Y)
    {
        for (auto* P : Node->Pins) if (P->Direction == EGPD_Input && P->PinType.PinCategory != K2::PC_Exec)
            for (auto* Other : P->LinkedTo)
            {
                auto* Source = Cast<UK2Node>(Other->GetOwningNode());
                if (!Source || !Source->IsNodePure() || Placed.Contains(Source)) continue;
                Placed.Add(Source);
                Source->NodePosX = Column;
                Source->NodePosY = Y;
                Y += 128 + Source->Pins.Num()*30;
                // Stay in this step's column: the previous step may have an
                // expression tree of its own at exactly the same height.
                Inputs(Source, Column, Y);
            }
    };
    TFunction<void(UEdGraphNode*, int32, int32)> Layout = [&](UEdGraphNode* Node, int32 X, int32 Y)
    {
        if (Placed.Contains(Node)) return;
        Placed.Add(Node);
        Node->NodePosX = X;
        Node->NodePosY = Y;
        int32 Bottom = Y + 180 + Node->Pins.Num()*32;
        Inputs(Node, X, Bottom);
        Lane = FMath::Max(Lane, Bottom + 240);
        bool Fork = false;
        for (auto* P : Node->Pins) if (P->Direction == EGPD_Output && P->PinType.PinCategory == K2::PC_Exec)
            for (auto* Other : P->LinkedTo)
            {
                Layout(Other->GetOwningNode(), X + 530, Fork ? Lane : Y);
                Fork = true;
            }
    };
    for (auto* Node : Graph->Nodes)
        if (Node->IsA<UK2Node_Event>() || Node->IsA<UK2Node_InputKey>()) Layout(Node, 0, Lane);
    return CompileBlueprint(BP);
}

bool Flow::Finish()
{
    if (!Compile()) return false;
    UE_LOG(LogDRGGraph, Display, TEXT("%s: %d nodes"), *BP->GetPathName(), Graph->Nodes.Num());
    return Save(BP);
}

void Flow::Step(UK2Node* Node)
{
    Wire(Out, Port(Node, K2::PN_Execute));
    Out = Port(Node, K2::PN_Then, EGPD_Output);
}

void Flow::Event(FName Name)
{
    auto* E = New<UK2Node_Event>();
    UFunction* EventFunction = BP->ParentClass->FindFunctionByName(Name);
    if (!EventFunction) UE_LOG(LogDRGGraph, Fatal, TEXT("Missing event %s.%s"), *BP->ParentClass->GetName(), *Name.ToString());
    E->EventReference.SetExternalMember(Name, EventFunction->GetOwnerClass());
    E->bOverrideFunction = true;
    E->AllocateDefaultPins();
    Out = Port(E, K2::PN_Then, EGPD_Output);
}

UK2Node_CustomEvent* Flow::Callback(const FString& Name, UFunction* Signature)
{
    return UK2Node_CustomEvent::CreateFromFunction(FVector2D::ZeroVector, Graph, Name, Signature, false);
}
void Flow::CustomEvent(FName Name)
{
    auto* E = New<UK2Node_CustomEvent>();
    E->CustomFunctionName = Name;
    E->AllocateDefaultPins();
    Out = Port(E, K2::PN_Then, EGPD_Output);
}

void Flow::Invoke(FName Name)
{
    auto* N = New<UK2Node_CallFunction>();
    N->FunctionReference.SetSelfMember(Name);
    N->AllocateDefaultPins();
    Step(N);
}

static UK2Node_CallArrayFunction* ArrayCall(Flow& G, FName Function, Pin Array)
{
    auto* N = G.New<UK2Node_CallArrayFunction>();
    N->SetFromFunction(UKismetArrayLibrary::StaticClass()->FindFunctionByName(Function));
    N->AllocateDefaultPins();
    Wire(Array, N->GetTargetArrayPin());
    return N;
}

Pin Flow::ArrayAt(Pin Array, Value Index)
{
    auto* N = ArrayCall(*this, "Array_Get", Array);
    Index.Apply(Port(N, "Index"));
    return Port(N, "Item", EGPD_Output);
}

Pin Flow::ArrayLength(Pin Array)
{
    return Port(ArrayCall(*this, "Array_Length", Array), K2::PN_ReturnValue, EGPD_Output);
}

UK2Node_CustomEvent* Flow::Bind(Pin Target, UClass* Type, FName Name, const FString& CallbackName)
{
    auto* P = FindFProperty<FMulticastDelegateProperty>(Type, Name);
    if (!P) UE_LOG(LogDRGGraph, Fatal, TEXT("Missing delegate %s.%s"), *Type->GetName(), *Name.ToString());
    auto* N = New<UK2Node_AddDelegate>();
    N->SetFromProperty(P, false, Type);
    N->AllocateDefaultPins();
    Wire(Target, Port(N, K2::PN_Self));
    auto* E = Callback(CallbackName, P->SignatureFunction);
    Wire(Port(E, UK2Node_Event::DelegateOutputName, EGPD_Output), N->GetDelegatePin());
    Step(N);
    return E;
}

Pin Flow::Branch(Pin Condition)
{
    auto* B = New<UK2Node_IfThenElse>();
    B->AllocateDefaultPins();
    Wire(Condition, B->GetConditionPin());
    Step(B);
    return B->GetElsePin();
}

Pin Flow::Self()
{
    auto* S = New<UK2Node_Self>();
    S->AllocateDefaultPins();
    return S->Pins[0];
}

Pin Flow::Get(FName Name)
{
    auto* V = New<UK2Node_VariableGet>();
    V->VariableReference.SetSelfMember(Name);
    V->AllocateDefaultPins();
    return Port(V, Name, EGPD_Output);
}

void Flow::Set(FName Name, Value From)
{
    auto* V = New<UK2Node_VariableSet>();
    V->VariableReference.SetSelfMember(Name);
    V->AllocateDefaultPins();
    From.Apply(Port(V, Name));
    Step(V);
}

Pin Flow::CastTo(UClass* Type, Pin Source)
{
    if (auto* Existing = Cast<UClass>(Source->PinType.PinSubCategoryObject.Get()))
        if (Existing->IsChildOf(Type)) return Source;
    auto* N = New<UK2Node_DynamicCast>();
    N->TargetType = Type;
    N->SetPurity(true);
    N->AllocateDefaultPins();
    Wire(Source, N->GetCastSourcePin());
    return N->GetCastResultPin();
}

Pin Flow::Call(UClass* Class, FName Name, Args Inputs, Pin Target)
{
    UFunction* Function = Class->FindFunctionByName(Name);
    if (!Function) UE_LOG(LogDRGGraph, Fatal, TEXT("Missing %s.%s"), *Class->GetName(), *Name.ToString());
    auto* N = New<UK2Node_CallFunction>();
    N->SetFromFunction(Function);
    N->AllocateDefaultPins();
    if (Target) Wire(Target, Port(N, K2::PN_Self));
    for (auto& In : Inputs) In.Source.Apply(Port(N, In.Name));
    if (!N->IsNodePure()) Step(N);
    return N->FindPin(K2::PN_ReturnValue, EGPD_Output);
}

Pin Flow::Method(Pin Target, FName Name, Args Inputs)
{
    return Call(CastChecked<UClass>(Target->PinType.PinSubCategoryObject.Get()), Name, Inputs, Target);
}

Pin Flow::Component(Pin Actor, UClass* Type)
{
    return CastTo(Type, Call(AActor::StaticClass(), "GetComponentByClass", {{"ComponentClass", Type}}, Actor));
}

Pin Flow::Spawn(Value Class, Pin Transform, Pin Owner)
{
    auto* S = New<UK2Node_SpawnActorFromClass>();
    S->AllocateDefaultPins();
    Class.Apply(Port(S, "Class"));
    Wire(Transform, Port(S, "SpawnTransform"));
    Value("AlwaysSpawn").Apply(Port(S, "CollisionHandlingOverride"));
    if (Owner) Wire(Owner, Port(S, "Owner"));
    Step(S);
    return Port(S, K2::PN_ReturnValue, EGPD_Output);
}
}
