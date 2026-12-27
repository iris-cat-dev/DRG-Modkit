#include "DRGInspectCommandlet.h"
#include "Animation/AnimSequenceBase.h"
#include "Animation/Skeleton.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "Blueprint/WidgetTree.h"
#include "Components/PanelSlot.h"
#include "Components/PanelWidget.h"
#include "Components/TextBlock.h"
#include "EdGraph/EdGraph.h"
#include "EdGraph/EdGraphPin.h"
#include "Engine/Blueprint.h"
#include "Engine/SkeletalMesh.h"
#include "Engine/SkeletalMeshSocket.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshSocket.h"
#include "Engine/Texture2D.h"
#include "FindInBlueprintManager.h"
#include "HAL/FileManager.h"
#include "K2Node_BaseMCDelegate.h"
#include "K2Node_CallFunction.h"
#include "K2Node_Event.h"
#include "K2Node_FunctionTerminator.h"
#include "K2Node_Variable.h"
#include "Materials/Material.h"
#include "Materials/MaterialExpression.h"
#include "Materials/MaterialInstance.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/Paths.h"
#include "Particles/Event/ParticleModuleEventGenerator.h"
#include "Particles/ParticleEmitter.h"
#include "Particles/ParticleLODLevel.h"
#include "Particles/ParticleModuleRequired.h"
#include "Particles/ParticleSystem.h"
#include "Particles/Spawn/ParticleModuleSpawn.h"
#include "Particles/TypeData/ParticleModuleTypeDataBase.h"
#include "Rendering/SkeletalMeshModel.h"
#include "Serialization/JsonWriter.h"
#include "StaticMeshResources.h"
#include "UObject/ObjectRedirector.h"
#include "UObject/ObjectVersion.h"
#include "UObject/PackageFileSummary.h"
#include "UObject/UObjectHash.h"
#include "UObject/UnrealType.h"
#include "WidgetBlueprint.h"

DEFINE_LOG_CATEGORY_STATIC(LogDRGInspect, Log, All);

namespace DRGInspect
{
using Writer = TJsonWriter<>;

static void Identity(Writer& W, const UObject* Object)
{
    W.WriteValue(TEXT("name"), Object->GetName());
    W.WriteValue(TEXT("class"), Object->GetClass()->GetName());
}

static void Reference(Writer& W, const TCHAR* Key, const UObject* Object)
{
    if (Object) W.WriteValue(Key, Object->GetPathName());
    else W.WriteNull(Key);
}

static void Vector(Writer& W, const TCHAR* Key, const FVector& V)
{
    W.WriteArrayStart(Key);
    W.WriteValue(V.X);
    W.WriteValue(V.Y);
    W.WriteValue(V.Z);
    W.WriteArrayEnd();
}

static void Relations(Writer& W, FName PackageName)
{
    auto& Registry = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry")).Get();
    // Referencers may be in packages that were never loaded in this process.
    Registry.SearchAllAssets(true);
    TArray<FName> Names;
    auto WriteNames = [&](const TCHAR* Key)
    {
        Names.Sort(FNameLexicalLess());
        W.WriteArrayStart(Key);
        for (const FName Name : Names) W.WriteValue(Name.ToString());
        W.WriteArrayEnd();
        Names.Reset();
    };
    Registry.GetDependencies(PackageName, Names);
    WriteNames(TEXT("dependencies"));
    Registry.GetReferencers(PackageName, Names);
    WriteNames(TEXT("referencers"));
}

static void PinType(Writer& W, const FEdGraphPinType& Type)
{
    W.WriteValue(TEXT("type"), Type.PinCategory.ToString());
    if (!Type.PinSubCategory.IsNone()) W.WriteValue(TEXT("subType"), Type.PinSubCategory.ToString());
    if (Type.PinSubCategoryObject.IsValid()) Reference(W, TEXT("typeObject"), Type.PinSubCategoryObject.Get());
    if (Type.bIsReference) W.WriteValue(TEXT("byRef"), true);
    if (Type.bIsConst) W.WriteValue(TEXT("const"), true);
    if (Type.ContainerType != EPinContainerType::None)
        W.WriteValue(TEXT("container"), StaticEnum<EPinContainerType>()->GetNameStringByValue(int64(Type.ContainerType)));
    if (Type.ContainerType == EPinContainerType::Map)
    {
        W.WriteValue(TEXT("valueType"), Type.PinValueType.TerminalCategory.ToString());
        Reference(W, TEXT("valueTypeObject"), Type.PinValueType.TerminalSubCategoryObject.Get());
    }
}

static void GraphNode(Writer& W, UEdGraphNode* Node)
{
    W.WriteObjectStart();
    Identity(W, Node);
    W.WriteValue(TEXT("id"), Node->NodeGuid.ToString());
    W.WriteValue(TEXT("x"), Node->NodePosX);
    W.WriteValue(TEXT("y"), Node->NodePosY);
    if (!Node->NodeComment.IsEmpty()) W.WriteValue(TEXT("comment"), Node->NodeComment);
    if (const auto* Call = Cast<UK2Node_CallFunction>(Node))
    {
        W.WriteValue(TEXT("function"), Call->FunctionReference.GetMemberName().ToString());
        Reference(W, TEXT("owner"), Call->FunctionReference.GetMemberParentClass());
    }
    else if (const auto* Event = Cast<UK2Node_Event>(Node))
        W.WriteValue(TEXT("function"), Event->GetFunctionName().ToString());
    else if (const auto* End = Cast<UK2Node_FunctionTerminator>(Node))
        W.WriteValue(TEXT("function"), End->FunctionReference.GetMemberName().ToString());
    else if (const auto* Variable = Cast<UK2Node_Variable>(Node))
        W.WriteValue(TEXT("variable"), Variable->GetVarName().ToString());
    else if (const auto* Delegate = Cast<UK2Node_BaseMCDelegate>(Node))
        W.WriteValue(TEXT("delegateProperty"), Delegate->GetPropertyName().ToString());
    W.WriteArrayStart(TEXT("pins"));
    for (const UEdGraphPin* Pin : Node->Pins)
    {
        if (!Pin) continue;
        W.WriteObjectStart();
        W.WriteValue(TEXT("id"), Pin->PinId.ToString());
        W.WriteValue(TEXT("name"), Pin->PinName.ToString());
        W.WriteValue(TEXT("direction"), Pin->Direction == EGPD_Input ? TEXT("in") : TEXT("out"));
        PinType(W, Pin->PinType);
        const FString Default = Pin->GetDefaultAsString();
        if (!Default.IsEmpty()) W.WriteValue(TEXT("default"), Default);
        if (Pin->ParentPin) W.WriteValue(TEXT("parentPin"), Pin->ParentPin->PinId.ToString());
        W.WriteArrayStart(TEXT("links"));
        for (const UEdGraphPin* Other : Pin->LinkedTo)
            if (Other) W.WriteValue(Other->PinId.ToString());
        W.WriteArrayEnd();
        W.WriteObjectEnd();
    }
    W.WriteArrayEnd();
    W.WriteObjectEnd();
}

static void Blueprint(Writer& W, UBlueprint* BP)
{
    W.WriteObjectStart(TEXT("blueprint"));
    Reference(W, TEXT("parentClass"), BP->ParentClass);
    Reference(W, TEXT("generatedClass"), BP->GeneratedClass);
    W.WriteArrayStart(TEXT("variables"));
    for (const FBPVariableDescription& Var : BP->NewVariables)
    {
        W.WriteObjectStart();
        W.WriteValue(TEXT("name"), Var.VarName.ToString());
        PinType(W, Var.VarType);
        W.WriteValue(TEXT("category"), Var.Category.ToString());
        W.WriteValue(TEXT("replicated"), (Var.PropertyFlags & CPF_Net) != 0);
        if (!Var.DefaultValue.IsEmpty()) W.WriteValue(TEXT("default"), Var.DefaultValue);
        W.WriteObjectEnd();
    }
    W.WriteArrayEnd();
    TArray<UEdGraph*> Graphs;
    BP->GetAllGraphs(Graphs);
    W.WriteArrayStart(TEXT("graphs"));
    for (UEdGraph* Graph : Graphs)
    {
        if (!Graph) continue;
        W.WriteObjectStart();
        Identity(W, Graph);
        W.WriteValue(TEXT("path"), Graph->GetPathName());
        W.WriteValue(TEXT("kind"), BP->UbergraphPages.Contains(Graph) ? TEXT("event") :
            BP->FunctionGraphs.Contains(Graph) ? TEXT("function") : BP->MacroGraphs.Contains(Graph) ? TEXT("macro") : TEXT("other"));
        W.WriteArrayStart(TEXT("nodes"));
        for (UEdGraphNode* Node : Graph->Nodes) if (Node) GraphNode(W, Node);
        W.WriteArrayEnd();
        W.WriteObjectEnd();
    }
    W.WriteArrayEnd();
    const auto* WidgetBP = Cast<UWidgetBlueprint>(BP);
    if (WidgetBP && WidgetBP->WidgetTree)
    {
        const auto* Tree = WidgetBP->WidgetTree;
        TArray<UWidget*> Widgets;
        Tree->GetAllWidgets(Widgets);
        if (Tree->RootWidget) W.WriteValue(TEXT("rootWidget"), Tree->RootWidget->GetName());
        W.WriteArrayStart(TEXT("widgets"));
        for (UWidget* Widget : Widgets)
        {
            if (!Widget) continue;
            W.WriteObjectStart();
            Identity(W, Widget);
            int32 Index = INDEX_NONE;
            if (auto* Panel = UWidgetTree::FindWidgetParent(Widget, Index))
            {
                W.WriteValue(TEXT("parent"), Panel->GetName());
                W.WriteValue(TEXT("childIndex"), Index);
            }
            if (Widget->Slot) W.WriteValue(TEXT("slot"), Widget->Slot->GetClass()->GetName());
            W.WriteValue(TEXT("visibility"), UEnum::GetValueAsString(Widget->GetVisibility()));
            if (auto* Text = Cast<UTextBlock>(Widget)) W.WriteValue(TEXT("text"), Text->GetText().ToString());
            W.WriteObjectEnd();
        }
        W.WriteArrayEnd();
    }
    W.WriteObjectEnd();
}

static void Bones(Writer& W, const FReferenceSkeleton& Ref)
{
    W.WriteArrayStart(TEXT("bones"));
    for (int32 Index = 0; Index < Ref.GetNum(); ++Index)
    {
        W.WriteObjectStart();
        W.WriteValue(TEXT("name"), Ref.GetBoneName(Index).ToString());
        W.WriteValue(TEXT("parent"), Ref.GetParentIndex(Index));
        W.WriteObjectEnd();
    }
    W.WriteArrayEnd();
}

template<class SocketType>
static void Sockets(Writer& W, const TArray<SocketType*>& Items)
{
    W.WriteArrayStart(TEXT("sockets"));
    for (const auto* Socket : Items)
    {
        if (!Socket) continue;
        W.WriteObjectStart();
        W.WriteValue(TEXT("name"), Socket->SocketName.ToString());
        if (const auto* Skel = Cast<USkeletalMeshSocket>(static_cast<const UObject*>(Socket)))
            W.WriteValue(TEXT("bone"), Skel->BoneName.ToString());
        Vector(W, TEXT("location"), Socket->RelativeLocation);
        Vector(W, TEXT("rotation"), Socket->RelativeRotation.Euler());
        Vector(W, TEXT("scale"), Socket->RelativeScale);
        W.WriteObjectEnd();
    }
    W.WriteArrayEnd();
}

template<class MaterialSlot>
static void MeshData(Writer& W, const FBoxSphereBounds& Bounds, const TArray<MaterialSlot>& Slots)
{
    W.WriteObjectStart(TEXT("bounds"));
    Vector(W, TEXT("origin"), Bounds.Origin);
    Vector(W, TEXT("extent"), Bounds.BoxExtent);
    W.WriteValue(TEXT("radius"), Bounds.SphereRadius);
    W.WriteObjectEnd();
    W.WriteArrayStart(TEXT("materials"));
    for (const auto& Slot : Slots)
    {
        W.WriteObjectStart();
        W.WriteValue(TEXT("name"), Slot.MaterialSlotName.ToString());
        Reference(W, TEXT("material"), Slot.MaterialInterface);
        W.WriteObjectEnd();
    }
    W.WriteArrayEnd();
}

static void StaticMesh(Writer& W, UStaticMesh* Mesh)
{
    W.WriteObjectStart(TEXT("mesh"));
    MeshData(W, Mesh->GetBounds(), Mesh->GetStaticMaterials());
    Sockets(W, Mesh->Sockets);
    W.WriteArrayStart(TEXT("lods"));
    if (const auto* Data = Mesh->GetRenderData())
    {
        for (int32 Index = 0; Index < Data->LODResources.Num(); ++Index)
        {
            const auto& LOD = Data->LODResources[Index];
            W.WriteObjectStart();
            W.WriteValue(TEXT("index"), Index);
            W.WriteValue(TEXT("vertices"), LOD.GetNumVertices());
            W.WriteValue(TEXT("triangles"), LOD.GetNumTriangles());
            W.WriteValue(TEXT("uvChannels"), LOD.GetNumTexCoords());
            W.WriteObjectEnd();
        }
    }
    W.WriteArrayEnd();
    W.WriteObjectEnd();
}

static void SkeletalMesh(Writer& W, USkeletalMesh* Mesh)
{
    W.WriteObjectStart(TEXT("mesh"));
    MeshData(W, Mesh->GetBounds(), Mesh->GetMaterials());
    Sockets(W, Mesh->GetActiveSocketList());
    Reference(W, TEXT("skeleton"), Mesh->GetSkeleton());
    Bones(W, Mesh->GetRefSkeleton());
    W.WriteArrayStart(TEXT("lods"));
    if (const auto* Model = Mesh->GetImportedModel())
    {
        for (int32 Index = 0; Index < Model->LODModels.Num(); ++Index)
        {
            const auto& LOD = Model->LODModels[Index];
            int64 Triangles = 0;
            for (const auto& Section : LOD.Sections) Triangles += Section.NumTriangles;
            W.WriteObjectStart();
            W.WriteValue(TEXT("index"), Index);
            W.WriteValue(TEXT("vertices"), int64(LOD.NumVertices));
            W.WriteValue(TEXT("triangles"), Triangles);
            W.WriteValue(TEXT("uvChannels"), int32(LOD.NumTexCoords));
            W.WriteObjectEnd();
        }
    }
    W.WriteArrayEnd();
    W.WriteObjectEnd();
}

static void MaterialParameters(Writer& W, UMaterialInterface* Mat)
{
    TArray<FMaterialParameterInfo> Infos;
    TArray<FGuid> Ids;
    auto Parameters = [&](const TCHAR* Kind, auto Enumerate, auto WriteValue)
    {
        Infos.Reset();
        Ids.Reset();
        (Mat->*Enumerate)(Infos, Ids);
        for (const FMaterialParameterInfo& Info : Infos)
        {
            W.WriteObjectStart();
            W.WriteValue(TEXT("name"), Info.Name.ToString());
            W.WriteValue(TEXT("type"), Kind);
            W.WriteValue(TEXT("association"), UEnum::GetValueAsString(Info.Association));
            W.WriteValue(TEXT("index"), Info.Index);
            WriteValue(Info);
            W.WriteObjectEnd();
        }
    };
    W.WriteArrayStart(TEXT("parameters"));
    Parameters(TEXT("scalar"), &UMaterialInterface::GetAllScalarParameterInfo, [&](const FMaterialParameterInfo& Info)
    {
        float Value;
        if (Mat->GetScalarParameterValue(Info, Value)) W.WriteValue(TEXT("value"), Value);
    });
    Parameters(TEXT("vector"), &UMaterialInterface::GetAllVectorParameterInfo, [&](const FMaterialParameterInfo& Info)
    {
        FLinearColor Color;
        if (!Mat->GetVectorParameterValue(Info, Color)) return;
        W.WriteArrayStart(TEXT("value"));
        W.WriteValue(Color.R);
        W.WriteValue(Color.G);
        W.WriteValue(Color.B);
        W.WriteValue(Color.A);
        W.WriteArrayEnd();
    });
    Parameters(TEXT("texture"), &UMaterialInterface::GetAllTextureParameterInfo, [&](const FMaterialParameterInfo& Info)
    {
        UTexture* Texture = nullptr;
        if (Mat->GetTextureParameterValue(Info, Texture)) Reference(W, TEXT("value"), Texture);
    });
    Parameters(TEXT("staticSwitch"), &UMaterialInterface::GetAllStaticSwitchParameterInfo, [&](const FMaterialParameterInfo& Info)
    {
        FGuid Id;
        bool Value;
        if (Mat->GetStaticSwitchParameterValue(Info, Value, Id)) W.WriteValue(TEXT("value"), Value);
    });
    W.WriteArrayEnd();
}

static void ExpressionLink(Writer& W, const FString& Name, int32 Index, const FExpressionInput& Input)
{
    W.WriteObjectStart();
    W.WriteValue(TEXT("name"), Name);
    W.WriteValue(TEXT("index"), Index);
    W.WriteValue(TEXT("source"), Input.Expression->GetName());
    W.WriteValue(TEXT("output"), Input.OutputIndex);
    W.WriteObjectEnd();
}

static void Material(Writer& W, UMaterialInterface* Mat)
{
    W.WriteObjectStart(TEXT("material"));
    auto* Instance = Cast<UMaterialInstance>(Mat);
    Reference(W, TEXT("parent"), Instance ? Instance->Parent : nullptr);
    W.WriteValue(TEXT("blendMode"), UEnum::GetValueAsString(Mat->GetBlendMode()));
    W.WriteValue(TEXT("twoSided"), Mat->IsTwoSided());
    W.WriteArrayStart(TEXT("shadingModels"));
    const auto Models = Mat->GetShadingModels();
    for (int32 I = 0; I < MSM_NUM; ++I)
    {
        const auto Model = static_cast<EMaterialShadingModel>(I);
        if (Models.HasShadingModel(Model)) W.WriteValue(UEnum::GetValueAsString(Model));
    }
    W.WriteArrayEnd();
    MaterialParameters(W, Mat);
    TSet<const UTexture*> Textures;
    Mat->GetReferencedTexturesAndOverrides(Textures);
    TArray<FString> Paths;
    for (const UTexture* Texture : Textures) if (Texture) Paths.Add(Texture->GetPathName());
    Paths.Sort();
    W.WriteValue(TEXT("textures"), Paths);

    UMaterial* Base = Mat->GetMaterial();
    Reference(W, TEXT("base"), Base);
    if (Base)
    {
        W.WriteValue(TEXT("domain"), UEnum::GetValueAsString(Base->MaterialDomain));
        W.WriteArrayStart(TEXT("expressions"));
        for (UMaterialExpression* Expr : Base->Expressions)
        {
            if (!Expr) continue;
            W.WriteObjectStart();
            Identity(W, Expr);
            TArray<FString> Captions;
            Expr->GetCaption(Captions);
            W.WriteValue(TEXT("caption"), FString::Join(Captions, TEXT(" ")));
            if (const auto* Texture = Expr->GetReferencedTexture()) Reference(W, TEXT("texture"), Texture);
            W.WriteArrayStart(TEXT("inputs"));
            const auto Inputs = Expr->GetInputs();
            for (int32 I = 0; I < Inputs.Num(); ++I)
                if (Inputs[I] && Inputs[I]->Expression)
                    ExpressionLink(W, Expr->GetInputName(I).ToString(), I, *Inputs[I]);
            W.WriteArrayEnd();
            W.WriteObjectEnd();
        }
        W.WriteArrayEnd();
        W.WriteArrayStart(TEXT("outputs"));
        for (int32 I = 0; I < MP_MAX; ++I)
        {
            const auto Property = static_cast<EMaterialProperty>(I);
            const auto* Input = Base->GetExpressionInputForProperty(Property);
            if (Input && Input->Expression) ExpressionLink(W, UEnum::GetValueAsString(Property), I, *Input);
        }
        W.WriteArrayEnd();
    }
    W.WriteObjectEnd();
}

// Traverse value containers only. UObject links are terminal, including emitter instances
// and distributions. Never follow links into other packages or export compiled byte arrays.
struct EffectFields
{
    Writer& W;
    int32 Remaining = 512;
    bool Truncated = false;

    template<class Container>
    void Fields(const UStruct* Type, const Container* Data, const FString& Prefix, int32 Depth)
    {
        for (TFieldIterator<FProperty> It(Type); It; ++It)
        {
            if (It->HasAnyPropertyFlags(CPF_Transient | CPF_Deprecated)) continue;
            if (Remaining <= 0) { Truncated = true; break; }
            Value(*It, It->ContainerPtrToValuePtr<void>(Data), Prefix + It->GetName(), Depth);
        }
    }

    void Value(FProperty* Prop, const void* Data, const FString& Key, int32 Depth)
    {
        --Remaining;
        if (auto* Ref = CastField<FObjectProperty>(Prop))
        {
            if (const UObject* Target = Ref->GetObjectPropertyValue(Data)) Reference(W, *Key, Target);
        }
        else if (auto* Struct = CastField<FStructProperty>(Prop))
        {
            if (Depth < 3) Fields(Struct->Struct, Data, Key + TEXT("."), Depth + 1);
            else Truncated = true;
        }
        else if (auto* Array = CastField<FArrayProperty>(Prop))
        {
            if (CastField<FNumericProperty>(Array->Inner)) return;
            FScriptArrayHelper Items(Array, Data);
            const int32 Count = Depth < 3 ? FMath::Min(Items.Num(), 128) : 0;
            if (Count < Items.Num()) Truncated = true;
            for (int32 I = 0; I < Count; ++I)
            {
                if (Remaining <= 0) { Truncated = true; break; }
                Value(Array->Inner, Items.GetRawPtr(I), Key + FString::Printf(TEXT("[%d]"), I), Depth + 1);
            }
        }
        else if (CastField<FEnumProperty>(Prop) || CastField<FNameProperty>(Prop) || CastField<FStrProperty>(Prop) ||
            CastField<FBoolProperty>(Prop) || CastField<FNumericProperty>(Prop) || CastField<FSoftObjectProperty>(Prop))
        {
            FString Text;
            Prop->ExportTextItem(Text, Data, nullptr, nullptr, PPF_None);
            if (Text.Len() > 512) { Text.LeftInline(512); Truncated = true; }
            if (!Text.IsEmpty()) W.WriteValue(Key, Text);
        }
    }
};

static void EffectObject(Writer& W, UObject* Object)
{
    Identity(W, Object);
    Reference(W, TEXT("path"), Object);
    EffectFields Fields{W};
    W.WriteObjectStart(TEXT("fields"));
    Fields.Fields(Object->GetClass(), Object, FString(), 0);
    W.WriteObjectEnd();
    if (Fields.Truncated) W.WriteValue(TEXT("truncated"), true);
}

static void Cascade(Writer& W, UParticleSystem* System)
{
    W.WriteObjectStart(TEXT("cascade"));
    W.WriteArrayStart(TEXT("emitters"));
    for (const auto* Emitter : System->Emitters)
    {
        if (!Emitter) continue;
        W.WriteObjectStart();
        Identity(W, Emitter);
        W.WriteValue(TEXT("emitterName"), Emitter->EmitterName.ToString());
        W.WriteArrayStart(TEXT("lods"));
        for (const auto* LOD : Emitter->LODLevels)
        {
            if (!LOD) continue;
            W.WriteObjectStart();
            W.WriteValue(TEXT("index"), LOD->Level);
            W.WriteValue(TEXT("enabled"), bool(LOD->bEnabled));
            if (LOD->RequiredModule) Reference(W, TEXT("material"), LOD->RequiredModule->Material);
            W.WriteArrayStart(TEXT("modules"));
            auto Module = [&](const TCHAR* Role, UParticleModule* Item)
            {
                if (!Item) return;
                W.WriteObjectStart();
                W.WriteValue(TEXT("role"), Role);
                W.WriteValue(TEXT("enabled"), bool(Item->bEnabled));
                EffectObject(W, Item);
                W.WriteObjectEnd();
            };
            Module(TEXT("required"), LOD->RequiredModule);
            Module(TEXT("spawn"), LOD->SpawnModule);
            Module(TEXT("typeData"), LOD->TypeDataModule);
            Module(TEXT("eventGenerator"), LOD->EventGenerator);
            for (UParticleModule* Item : LOD->Modules)
                if (Item != LOD->EventGenerator && Item != LOD->TypeDataModule && Item != LOD->SpawnModule && Item != LOD->RequiredModule)
                    Module(TEXT("module"), Item);
            W.WriteArrayEnd();
            W.WriteObjectEnd();
        }
        W.WriteArrayEnd();
        W.WriteObjectEnd();
    }
    W.WriteArrayEnd();
    W.WriteObjectEnd();
}

static void Niagara(Writer& W, UObject* Asset)
{
    W.WriteObjectStart(TEXT("niagara"));
    EffectObject(W, Asset);
    TArray<UObject*> Objects;
    GetObjectsWithOuter(Asset, Objects, true, RF_Transient);
    W.WriteArrayStart(TEXT("objects"));
    int32 Count = 0;
    for (UObject* Obj : Objects)
    {
        const FString Type = Obj->GetClass()->GetName();
        if (Type != TEXT("NiagaraEmitter") && Type != TEXT("NiagaraScript") &&
            !Type.EndsWith(TEXT("RendererProperties")) && !Type.StartsWith(TEXT("NiagaraDataInterface")) &&
            !Type.StartsWith(TEXT("NiagaraSimulationStage")) && Type != TEXT("NiagaraNodeFunctionCall")) continue;
        if (Count == 512) break;
        W.WriteObjectStart();
        EffectObject(W, Obj);
        W.WriteObjectEnd();
        ++Count;
    }
    W.WriteArrayEnd();
    if (Count == 512) W.WriteValue(TEXT("objectLimitReached"), true);
    W.WriteObjectEnd();
}

static void Inspect(Writer& W, const FString& Path, UObject* Asset)
{
    W.WriteObjectStart();
    W.WriteValue(TEXT("path"), Path);
    Reference(W, TEXT("objectPath"), Asset);
    Identity(W, Asset);
    Relations(W, FName(*Path));
    if (auto* BP = Cast<UBlueprint>(Asset)) Blueprint(W, BP);
    else if (auto* Static = Cast<UStaticMesh>(Asset)) StaticMesh(W, Static);
    else if (auto* Skinned = Cast<USkeletalMesh>(Asset)) SkeletalMesh(W, Skinned);
    else if (auto* Skeleton = Cast<USkeleton>(Asset))
    {
        W.WriteObjectStart(TEXT("skeleton"));
        Bones(W, Skeleton->GetReferenceSkeleton());
        Sockets(W, Skeleton->Sockets);
        W.WriteObjectEnd();
    }
    else if (auto* Mat = Cast<UMaterialInterface>(Asset)) Material(W, Mat);
    else if (auto* Particles = Cast<UParticleSystem>(Asset)) Cascade(W, Particles);
    else if (Asset->GetClass()->GetName().StartsWith(TEXT("Niagara"))) Niagara(W, Asset);
    else if (auto* Texture = Cast<UTexture>(Asset))
    {
        W.WriteObjectStart(TEXT("texture"));
        W.WriteValue(TEXT("width"), Texture->GetSurfaceWidth());
        W.WriteValue(TEXT("height"), Texture->GetSurfaceHeight());
        W.WriteValue(TEXT("sRGB"), bool(Texture->SRGB));
        W.WriteValue(TEXT("compression"), UEnum::GetValueAsString(Texture->CompressionSettings));
        if (auto* Image = Cast<UTexture2D>(Texture)) W.WriteValue(TEXT("mips"), Image->GetNumMips());
        W.WriteObjectEnd();
    }
    else if (auto* Anim = Cast<UAnimationAsset>(Asset))
    {
        W.WriteObjectStart(TEXT("animation"));
        Reference(W, TEXT("skeleton"), Anim->GetSkeleton());
        if (auto* Sequence = Cast<UAnimSequenceBase>(Anim))
        {
            W.WriteValue(TEXT("seconds"), Sequence->GetPlayLength());
            W.WriteValue(TEXT("frames"), Sequence->GetNumberOfFrames());
            W.WriteArrayStart(TEXT("notifies"));
            for (const auto& Notify : Sequence->Notifies)
            {
                W.WriteObjectStart();
                W.WriteValue(TEXT("name"), Notify.NotifyName.ToString());
                W.WriteValue(TEXT("seconds"), Notify.GetTriggerTime());
                W.WriteObjectEnd();
            }
            W.WriteArrayEnd();
        }
        W.WriteObjectEnd();
    }
    W.WriteObjectEnd();
}

static bool EditorPackage(const FString& Path)
{
    FString Filename;
    if (!FPackageName::DoesPackageExist(Path, nullptr, &Filename, false)) return false;
    TUniquePtr<FArchive> File(IFileManager::Get().CreateFileReader(*Filename));
    if (!File) return false;
    FPackageFileSummary Summary;
    *File << Summary;
    return !File->IsError() && uint32(Summary.Tag) == PACKAGE_FILE_TAG &&
        !(Summary.PackageFlags & (PKG_Cooked | PKG_FilterEditorOnly));
}
}

int32 UDRGInspectCommandlet::Main(const FString& Params)
{
    FString Path, Output;
    if (!FParse::Value(*Params, TEXT("-Asset="), Path, false) ||
        (!Path.StartsWith(TEXT("/Game/"), ESearchCase::CaseSensitive) && !Path.StartsWith(TEXT("/Engine/"), ESearchCase::CaseSensitive)) ||
        !FPackageName::IsValidLongPackageName(Path, true) ||
        !FParse::Value(*Params, TEXT("-Output="), Output, false) || FPaths::IsRelative(Output) ||
        !FPaths::GetExtension(Output).Equals(TEXT("json"), ESearchCase::IgnoreCase))
    {
        UE_LOG(LogDRGInspect, Error, TEXT("Expected -Asset=/Game/Folder/Name or /Engine/Folder/Name and -Output=<absolute path>.json"));
        return 1;
    }
    if (!DRGInspect::EditorPackage(Path))
    {
        UE_LOG(LogDRGInspect, Error, TEXT("Missing or unsupported editor package: %s"), *Path);
        return 1;
    }
    FFindInBlueprintSearchManager::Get();
    const FString ObjectPath = Path + TEXT(".") + FPackageName::GetLongPackageAssetName(Path);
    UObject* Asset = LoadObject<UObject>(nullptr, *ObjectPath, nullptr, LOAD_NoRedirects);
    if (!Asset || Asset->IsA<UObjectRedirector>() || !Asset->IsAsset())
    {
        UE_LOG(LogDRGInspect, Error, TEXT("Could not load top-level asset: %s"), *ObjectPath);
        return 1;
    }
    FString Json;
    auto Writer = TJsonWriterFactory<>::Create(&Json);
    DRGInspect::Inspect(*Writer, Path, Asset);
    if (!Writer->Close() || !IFileManager::Get().MakeDirectory(*FPaths::GetPath(Output), true) ||
        !FFileHelper::SaveStringToFile(Json, *Output, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM))
    {
        UE_LOG(LogDRGInspect, Error, TEXT("Could not write report: %s"), *Output);
        return 1;
    }
    UE_LOG(LogDRGInspect, Display, TEXT("DRG_INSPECT_OK %s %s"), *Path, *Output);
    return 0;
}
