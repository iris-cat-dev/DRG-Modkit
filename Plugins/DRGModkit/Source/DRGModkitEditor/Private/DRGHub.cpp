#include "DRGHub.h"
#include "Blueprint/WidgetBlueprintLibrary.h"
#include "K2Node_FunctionEntry.h"
#include "K2Node_FunctionResult.h"
#include "K2Node_MakeArray.h"
#include "Misc/PackageName.h"
#include "UObject/MetaData.h"
#include "UObject/Package.h"

namespace DRGHub
{
using namespace DRGModkit;

static const FName VirtualMarker(TEXT("DRGModkitVirtual"));

struct Method
{
    FName Name;
    TArray<FName> Outputs;
};

// Hub 1.2 owns the complete API at runtime. Only declare methods we actually implement.
static UClass* Declaration(const TCHAR* Leaf, UClass* Page)
{
    const FString Path = FString(TEXT("/Game/_ModHub/")) + Leaf;
    const TArray<Method> Methods = Page ? TArray<Method>{
        {"GetModInfo", {"ModName", "ModAuthor", "ModVersion"}}, {"GetModPages", {"HubPages"}}
    } : TArray<Method>{{"GetPageInfo", {"PageName"}}, {"GetContainerMode", {"bStretchToContainer"}}};
    if (FPackageName::DoesPackageExist(Path))
    {
        auto* BP = LoadObject<UBlueprint>(nullptr, *(Path + TEXT(".") + Leaf));
        auto* Meta = BP ? FindObjectFast<UMetaData>(BP->GetOutermost(), NAME_PackageMetaData) : nullptr;
        if (!Meta || Meta->GetValue(BP, VirtualMarker) != TEXT("1") || BP->BlueprintType != BPTYPE_Interface ||
            BP->Status == BS_Error || !BP->GeneratedClass) return nullptr;
        for (auto& Method : Methods)
        {
            UFunction* F = BP->GeneratedClass->FindFunctionByName(Method.Name);
            if (!F || F->NumParms != Method.Outputs.Num()) return nullptr;
            int32 Index = 0;
            for (TFieldIterator<FProperty> It(F); It && It->HasAnyPropertyFlags(CPF_Parm); ++It)
            {
                const FName Name = It->GetFName();
                if (Method.Outputs[Index++] != Name || !It->HasAnyPropertyFlags(CPF_OutParm) ||
                    It->HasAnyPropertyFlags(CPF_ReferenceParm | CPF_ReturnParm)) return nullptr;
                if (Name == "HubPages")
                {
                    auto* Array = CastField<FArrayProperty>(*It);
                    auto* Inner = Array ? CastField<FInterfaceProperty>(Array->Inner) : nullptr;
                    if (!Inner || Inner->InterfaceClass != Page) return nullptr;
                }
                else if (Name == "bStretchToContainer" ? !It->IsA<FBoolProperty>() : !It->IsA<FTextProperty>()) return nullptr;
            }
            if (Index != Method.Outputs.Num()) return nullptr;
        }
        return BP->GeneratedClass;
    }
    if (!CanCreatePackage(Path)) return nullptr;
    auto* BP = FKismetEditorUtilities::CreateBlueprint(UInterface::StaticClass(), CreatePackage(*Path), Leaf,
        BPTYPE_Interface, UBlueprint::StaticClass(), UBlueprintGeneratedClass::StaticClass());
    if (!BP) return nullptr;
    for (auto& Method : Methods)
    {
        auto* Graph = FBlueprintEditorUtils::CreateNewGraph(BP, Method.Name, UEdGraph::StaticClass(), K2::StaticClass());
        FBlueprintEditorUtils::AddFunctionGraph<UClass>(BP, Graph, true, nullptr);
        TArray<UK2Node_FunctionEntry*> Entries;
        Graph->GetNodesOfClass(Entries);
        if (Entries.Num() != 1) return nullptr;
        auto* Result = FBlueprintEditorUtils::FindOrCreateFunctionResultNode(Entries[0]);
        for (FName Name : Method.Outputs)
        {
            FEdGraphPinType Type;
            Type.PinCategory = Name == "bStretchToContainer" ? K2::PC_Boolean : K2::PC_Text;
            if (Name == "HubPages")
            {
                Type.PinCategory = K2::PC_Interface;
                Type.PinSubCategoryObject = Page;
                Type.ContainerType = EPinContainerType::Array;
            }
            if (!Result->CreateUserDefinedPin(Name, Type, EGPD_Input)) return nullptr;
        }
    }
    UMetaData* Meta = BP->GetOutermost()->GetMetaData();
    Meta->RootMetaDataMap.Add(VirtualMarker, TEXT("1"));
    Meta->SetValue(BP, VirtualMarker, TEXT("1"));
    return CompileBlueprint(BP) && Save(BP) ? BP->GeneratedClass : nullptr;
}

UEdGraph* Implementation(UBlueprint* BP, FName Function)
{
    for (const auto& Impl : BP->ImplementedInterfaces)
        for (UEdGraph* Graph : Impl.Graphs)
            if (Graph->GetFName() == Function) return Graph;
    UE_LOG(LogTemp, Fatal, TEXT("No Hub implementation for %s"), *Function.ToString());
    return nullptr;
}

static UK2Node_FunctionResult* ResultOf(UEdGraph* Graph)
{
    TArray<UK2Node_FunctionResult*> Nodes;
    Graph->GetNodesOfClass(Nodes);
    return Nodes[0];
}

void ResultText(UEdGraph* Graph, FName Output, const FString& Text)
{
    GetDefault<K2>()->TrySetDefaultText(*Port(ResultOf(Graph), Output), FText::AsCultureInvariant(Text));
}

// The Hub may call GetModPages multiple times, even before ModRegistered. Return the same instance.
static bool Bridge(const Recipe& Mod, UClass* Page, UClass* Interface, UClass* PageInterface)
{
    Flow G(Mod.Root + TEXT("BP_HubBridge"));
    G.Obj("SettingsPage", Page);
    if (!FBlueprintEditorUtils::ImplementNewInterface(G.BP, Interface->GetFName())) return false;
    auto* Info = Implementation(G.BP, "GetModInfo");
    ResultText(Info, "ModName", Mod.Title);
    ResultText(Info, "ModAuthor", Mod.Author);
    ResultText(Info, "ModVersion", Mod.Version);
    G.Graph = Implementation(G.BP, "GetModPages");
    auto* Result = ResultOf(G.Graph);
    auto* Exec = Port(Result, K2::PN_Execute);
    G.Out = Exec->LinkedTo[0];
    Exec->BreakAllPinLinks();
    Pin Cached = G.Branch(G.Not(G.Valid(G.Get("SettingsPage"))));
    Pin PC = G.Call(Game::StaticClass(), "GetPlayerController", {{"PlayerIndex", 0}});
    Pin Created = G.Call(UWidgetBlueprintLibrary::StaticClass(), "Create", {{"WidgetType", Page}, {"OwningPlayer", PC}});
    G.Set("SettingsPage", G.CastTo(Page, Created));
    Wire(G.Out, Exec);
    Wire(Cached, Exec);
    auto* Array = G.New<UK2Node_MakeArray>();
    Array->AllocateDefaultPins();
    Wire(Array->GetOutputPin(), Port(Result, "HubPages"));
    Wire(G.CastTo(PageInterface, G.Get("SettingsPage")), Port(Array, "[0]"));
    int32 X = 0;
    for (auto* Node : G.Graph->Nodes)
        if (Node != Result && !Node->IsA<UK2Node_FunctionEntry>())
        {
            Node->NodePosX = X += 320;
            Node->NodePosY = CastChecked<UK2Node>(Node)->IsNodePure() ? 320 : 0;
        }
    Result->NodePosX = X + 320;
    return CompileBlueprint(G.BP) && Save(G.BP);
}

bool Generate(const Recipe& Mod, UClass* Greeting)
{
    UClass* PageInterface = Declaration(TEXT("IHubPageWidget"), nullptr);
    UClass* ModInterface = PageInterface ? Declaration(TEXT("IHubMod"), PageInterface) : nullptr;
    if (!ModInterface)
    {
        UE_LOG(LogTemp, Error, TEXT("Cannot create or reuse /Game/_ModHub declarations. Refusing to replace incompatible assets."));
        return false;
    }
    UClass* Entry = BuildEntry(Mod, Greeting);
    UClass* Page = Entry ? BuildPage(Mod, Entry, PageInterface) : nullptr;
    return Page && Bridge(Mod, Page, ModInterface, PageInterface);
}
}
