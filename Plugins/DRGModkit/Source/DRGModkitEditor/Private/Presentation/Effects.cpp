#include "Presentation/Presentation.h"
#include "Distributions/DistributionFloatConstant.h"
#include "Distributions/DistributionFloatConstantCurve.h"
#include "Distributions/DistributionFloatUniform.h"
#include "Distributions/DistributionVectorConstant.h"
#include "Distributions/DistributionVectorUniform.h"
#include "Engine/Texture2D.h"
#include "IImageWrapper.h"
#include "IImageWrapperModule.h"
#include "Materials/Material.h"
#include "Materials/MaterialExpressionAdd.h"
#include "Materials/MaterialExpressionConstant2Vector.h"
#include "Materials/MaterialExpressionMultiply.h"
#include "Materials/MaterialExpressionScalarParameter.h"
#include "Materials/MaterialExpressionSine.h"
#include "Materials/MaterialExpressionSphereMask.h"
#include "Materials/MaterialExpressionTextureCoordinate.h"
#include "Materials/MaterialExpressionTextureSample.h"
#include "Materials/MaterialExpressionTime.h"
#include "Materials/MaterialExpressionVectorParameter.h"
#include "Materials/MaterialExpressionVertexNormalWS.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Particles/Color/ParticleModuleColorOverLife.h"
#include "Particles/Lifetime/ParticleModuleLifetime.h"
#include "Particles/Location/ParticleModuleLocationPrimitiveSphere.h"
#include "Particles/ParticleLODLevel.h"
#include "Particles/ParticleModuleRequired.h"
#include "Particles/ParticleSpriteEmitter.h"
#include "Particles/ParticleSystem.h"
#include "Particles/Size/ParticleModuleSize.h"
#include "Particles/Spawn/ParticleModuleSpawn.h"
#include "UObject/Package.h"

namespace DRGPresentation
{
namespace FX
{
template<class T>
static T* Asset(const FRecipe& R, const TCHAR* Name, bool Verify)
{
    const FString Package = R.Package(Name);
    if (!Verify)
        return CanCreatePackage(Package) ? NewObject<T>(CreatePackage(*Package), FName(Name), RF_Public | RF_Standalone) : nullptr;
    const FString Path = Package + TEXT(".") + Name;
    auto* Result = LoadObject<T>(nullptr, *Path, nullptr, LOAD_NoRedirects);
    return Result && Result->GetPathName().Equals(Path, ESearchCase::CaseSensitive) ? Result : nullptr;
}

static bool Color(const FJsonObject& Config, FVector& RGB)
{
    if (!Config.HasField(TEXT("color"))) return true;
    const TArray<TSharedPtr<FJsonValue>>* Values;
    if (!Config.TryGetArrayField(TEXT("color"), Values) || Values->Num() != 3) return false;
    for (int32 I = 0; I < 3; ++I)
    {
        double Value;
        if (!(*Values)[I]->TryGetNumber(Value) || !(Value >= 0 && Value <= 1)) return false;
        RGB[I] = float(Value);
    }
    return true;
}

static float Number(const FJsonObject& Config, const TCHAR* Key, float Default)
{
    return Config.HasField(Key) ? float(Config.GetNumberField(Key)) : Default;
}

static UTexture2D* Texture(const FRecipe& R, const FString& File, bool Verify)
{
    const FString Path = FPaths::ConvertRelativePathToFull(FPaths::ConvertRelativePathToFull(FPaths::ProjectDir()), File);
    auto& Images = FModuleManager::LoadModuleChecked<IImageWrapperModule>(TEXT("ImageWrapper"));
    auto PNG = Images.CreateImageWrapper(EImageFormat::PNG);
    TArray<uint8> Bytes;
    if (!FFileHelper::LoadFileToArray(Bytes, *Path) || Bytes.Num() < 33 || !PNG ||
        !PNG->SetCompressed(Bytes.GetData(), Bytes.Num())) return nullptr;
    const int32 Width = PNG->GetWidth(), Height = PNG->GetHeight();
    TArray64<uint8> Pixels;
    if (Width < 1 || Width > 8192 || Height < 1 || Height > 8192 || PNG->GetBitDepth() != 8 ||
        !PNG->GetRaw(ERGBFormat::BGRA, 8, Pixels) || Pixels.Num() != Width * Height * 4) return nullptr;
    auto* T = Asset<UTexture2D>(R, TEXT("T_Surface"), Verify);
    if (!T) return nullptr;
    if (!Verify)
    {
        T->Source.Init(Width, Height, 1, 1, TSF_BGRA8, Pixels.GetData());
        T->SRGB = true;
        T->CompressionSettings = TC_Default;
        if (!FMath::IsPowerOfTwo(Width) || !FMath::IsPowerOfTwo(Height))
        {
            T->MipGenSettings = TMGS_NoMipmaps;
            T->NeverStream = true;
        }
        T->PostEditChange();
        return Save(T) ? T : nullptr;
    }
    TArray64<uint8> Actual;
    return T->SRGB && T->CompressionSettings == TC_Default && T->Source.GetFormat() == TSF_BGRA8 &&
        T->Source.GetSizeX() == Width && T->Source.GetSizeY() == Height &&
        T->Source.GetMipData(Actual, 0) && Actual == Pixels ? T : nullptr;
}

// Work backwards from the material outputs. Reload follows the same edges without editing the graph.
struct FGraph
{
    UMaterial* M;
    bool Verify;

    template<class T>
    T* Node(FExpressionInput& Input, int32 X, int32 Y)
    {
        if (Verify)
            return Input.OutputIndex == 0 && M->Expressions.Contains(Input.Expression) ? Cast<T>(Input.Expression) : nullptr;
        auto* E = NewObject<T>(M);
        E->MaterialExpressionEditorX = X;
        E->MaterialExpressionEditorY = Y;
        M->Expressions.Add(E);
        Input.Connect(0, E);
        return E;
    }

    bool Link(FExpressionInput& Input, UMaterialExpression* E, int32 Output = 0)
    {
        if (!Verify) Input.Connect(Output, E);
        return Input.Expression == E && Input.OutputIndex == Output;
    }

    bool Scalar(FExpressionInput& Input, FName Name, float Value, int32 X, int32 Y)
    {
        auto* P = Node<UMaterialExpressionScalarParameter>(Input, X, Y);
        if (!P) return false;
        if (!Verify)
        {
            P->ParameterName = Name;
            P->DefaultValue = Value;
        }
        return P->ParameterName == Name && P->DefaultValue == Value && !P->bUseCustomPrimitiveData;
    }
};

static bool Surface(const FRecipe& R, const FJsonObject& Config, FGraph G)
{
    FVector RGB = FVector::OneVector;
    if (!Color(Config, RGB)) return false;
    const float Opacity = Number(Config, TEXT("opacity"), 1.f);
    const float Glow = Number(Config, TEXT("emissive"), 0.f);
    const float Pulse = Number(Config, TEXT("pulse"), 0.f);
    const float Displacement = Number(Config, TEXT("displacement"), 0.f);
    const float Hertz = Number(Config, TEXT("frequency"), 1.f);
    if (Hertz <= 0.f || Opacity < 0.f || Opacity > 1.f) return false;
    auto* M = G.M;
    const auto Blend = Opacity < 1.f ? BLEND_Translucent : BLEND_Opaque;
    if (!G.Verify)
    {
        M->BlendMode = Blend;
        M->SetShadingModel(MSM_DefaultLit);
        M->TranslucencyLightingMode = TLM_Surface;
    }
    if (M->BlendMode != Blend || !M->GetShadingModels().HasShadingModel(MSM_DefaultLit) ||
        (Opacity < 1.f && M->TranslucencyLightingMode != TLM_Surface)) return false;

    FExpressionInput* Tint = &M->BaseColor;
    FExpressionInput* Alpha = &M->Opacity;
    if (Config.HasField(TEXT("texture")))
    {
        FString File;
        if (!Config.TryGetStringField(TEXT("texture"), File)) return false;
        auto* T = Texture(R, File, G.Verify);
        auto* Paint = G.Node<UMaterialExpressionMultiply>(M->BaseColor, -650, -370);
        if (!T || !Paint) return false;
        auto* Sample = G.Node<UMaterialExpressionTextureSample>(Paint->A, -940, -460);
        if (!Sample) return false;
        if (!G.Verify)
        {
            Sample->Texture = T;
            Sample->AutoSetSampleType();
        }
        if (Sample->Texture != T || Sample->SamplerType != SAMPLERTYPE_Color || Sample->ConstCoordinate != 0) return false;
        Tint = &Paint->B;
        if (Opacity < 1.f)
        {
            auto* Mask = G.Node<UMaterialExpressionMultiply>(M->Opacity, -230, -80);
            if (!Mask || !G.Link(Mask->A, Sample, 4)) return false;
            Alpha = &Mask->B;
        }
    }
    const FLinearColor ColorValue(RGB.X, RGB.Y, RGB.Z);
    auto* Base = G.Node<UMaterialExpressionVectorParameter>(*Tint, -940, -180);
    if (!Base) return false;
    if (!G.Verify)
    {
        Base->ParameterName = TEXT("Color");
        Base->DefaultValue = ColorValue;
    }
    if (Base->ParameterName != TEXT("Color") || Base->DefaultValue != ColorValue || Base->bUseCustomPrimitiveData) return false;
    if (Opacity < 1.f && !G.Scalar(*Alpha, "Opacity", Opacity, -500, -50)) return false;

    // One clock drives light in [Glow, Glow + Pulse] and signed motion along the vertex normal.
    auto* Light = G.Node<UMaterialExpressionMultiply>(M->EmissiveColor, -230, 140);
    if (!Light || !G.Link(Light->A, M->BaseColor.Expression)) return false;
    FExpressionInput* Intensity = &Light->B;
    UMaterialExpressionSine* Wave = nullptr;
    auto Oscillator = [&](FExpressionInput& Input)
    {
        if (Wave) return G.Link(Input, Wave);
        Wave = G.Node<UMaterialExpressionSine>(Input, -1320, 550);
        if (!Wave) return false;
        if (!G.Verify) Wave->Period = 1.f / Hertz;
        return Wave->Period == 1.f / Hertz && G.Node<UMaterialExpressionTime>(Wave->Input, -1520, 550) != nullptr;
    };
    if (Pulse > 0.f)
    {
        auto* Sum = G.Node<UMaterialExpressionAdd>(Light->B, -450, 230);
        if (!Sum) return false;
        Intensity = &Sum->A;
        auto* Gain = G.Node<UMaterialExpressionMultiply>(Sum->B, -660, 340);
        if (!Gain || !G.Scalar(Gain->A, "Pulse", Pulse, -920, 220)) return false;
        auto* Half = G.Node<UMaterialExpressionMultiply>(Gain->B, -890, 410);
        if (!Half) return false;
        auto* Shift = G.Node<UMaterialExpressionAdd>(Half->A, -1110, 410);
        if (!Shift || !Oscillator(Shift->A)) return false;
        if (!G.Verify)
        {
            Half->ConstB = .5f;
            Shift->ConstB = 1.f;
        }
        if (Half->ConstB != .5f || Shift->ConstB != 1.f || Half->B.Expression || Shift->B.Expression) return false;
    }
    if (!G.Scalar(*Intensity, "Emissive", Glow, -680, 110)) return false;
    if (Displacement > 0.f)
    {
        auto* Offset = G.Node<UMaterialExpressionMultiply>(M->WorldPositionOffset, -240, 630);
        if (!Offset || !G.Node<UMaterialExpressionVertexNormalWS>(Offset->A, -510, 540)) return false;
        auto* Distance = G.Node<UMaterialExpressionMultiply>(Offset->B, -510, 720);
        if (!Distance || !Oscillator(Distance->A) || !G.Scalar(Distance->B, "Displacement", Displacement, -820, 800)) return false;
    }
    else if (M->WorldPositionOffset.Expression) return false;
    return true;
}

static bool Sprite(FGraph G)
{
    // The particle color expression is reflected but its StaticClass isn't exported in 4.27.
    auto* ColorType = FindObject<UClass>(nullptr, TEXT("/Script/Engine.MaterialExpressionParticleColor"));
    if (!ColorType) return false;
    auto* M = G.M;
    if (!G.Verify)
    {
        M->bUsedWithParticleSprites = true;
        M->SetShadingModel(MSM_Unlit);
        M->BlendMode = BLEND_Translucent;
        auto* Tint = NewObject<UMaterialExpression>(M, ColorType);
        Tint->MaterialExpressionEditorX = -660;
        Tint->MaterialExpressionEditorY = -160;
        M->Expressions.Add(Tint);
        M->EmissiveColor.Connect(0, Tint);
    }
    auto* Tint = M->EmissiveColor.Expression;
    if (!Tint || !Tint->IsA(ColorType) || M->EmissiveColor.OutputIndex || !M->bUsedWithParticleSprites ||
        M->BlendMode != BLEND_Translucent || !M->GetShadingModels().HasShadingModel(MSM_Unlit)) return false;
    auto* Alpha = G.Node<UMaterialExpressionMultiply>(M->Opacity, -220, 110);
    if (!Alpha || !G.Link(Alpha->A, Tint, 4)) return false;
    auto* Falloff = G.Node<UMaterialExpressionSphereMask>(Alpha->B, -470, 290);
    if (!Falloff || !G.Node<UMaterialExpressionTextureCoordinate>(Falloff->A, -720, 200)) return false;
    auto* Center = G.Node<UMaterialExpressionConstant2Vector>(Falloff->B, -720, 420);
    if (!Center) return false;
    if (!G.Verify)
    {
        Center->R = Center->G = .5f;
        Falloff->AttenuationRadius = .5f;
        Falloff->HardnessPercent = 15.f;
    }
    return Center->R == .5f && Center->G == .5f && Falloff->AttenuationRadius == .5f &&
        Falloff->HardnessPercent == 15.f && !Falloff->Radius.Expression && !Falloff->Hardness.Expression;
}

struct FBurst
{
    FVector RGB = FVector::OneVector;
    float Size, Speed, Lifetime;
    int32 Count;

    bool Read(const FJsonObject& Config)
    {
        Size = Number(Config, TEXT("size"), 6.f);
        Speed = Number(Config, TEXT("speed"), 80.f);
        Lifetime = Number(Config, TEXT("lifetime"), .5f);
        Count = 12;
        if (Config.HasField(TEXT("count")) && !Config.TryGetNumberField(TEXT("count"), Count)) return false;
        return Count >= 1 && Count <= 512 && Lifetime > 0.f && Size > 0.f && Speed >= 0.f && Color(Config, RGB);
    }
};

static void Constant(FRawDistributionFloat& Value, float NumberValue)
{
    auto* Dist = CastChecked<UDistributionFloatConstant>(Value.Distribution);
    Dist->Constant = NumberValue;
    Dist->bIsDirty = true;
}

static bool Burst(UParticleSystem* PS, UMaterial* M, const FBurst& B)
{
    PS->bAutoDeactivate = true;
    PS->LODDistances.Add(0.f);
    PS->LODSettings.AddDefaulted();
    auto* E = NewObject<UParticleSpriteEmitter>(PS);
    PS->Emitters.Add(E);
    E->SetEmitterName(TEXT("Burst"));
    if (E->CreateLODLevel(0) != 0) return false;
    auto* LOD = E->LODLevels[0];
    auto* Required = LOD->RequiredModule;
    Required->Material = M;
    Required->ScreenAlignment = PSA_Square;
    Required->bUseLocalSpace = false;
    Required->EmitterLoops = 1;
    Required->EmitterDuration = B.Lifetime;
    Required->bKillOnDeactivate = true;
    Required->bKillOnCompleted = true;
    auto* Spawn = LOD->SpawnModule;
    Constant(Spawn->Rate, 0.f);
    Spawn->ParticleBurstMethod = EPBM_Instant;
    Spawn->BurstList.AddDefaulted_GetRef().Count = B.Count;

    auto* Life = NewObject<UParticleModuleLifetime>(PS);
    auto* Seconds = CastChecked<UDistributionFloatUniform>(Life->Lifetime.Distribution);
    Seconds->Min = Seconds->Max = B.Lifetime;
    Seconds->bIsDirty = true;
    auto* Size = NewObject<UParticleModuleSize>(PS);
    auto* Diameter = CastChecked<UDistributionVectorUniform>(Size->StartSize.Distribution);
    Diameter->Min = Diameter->Max = FVector(B.Size);
    Diameter->bIsDirty = true;
    // Cascade multiplies the sphere offset by VelocityScale. A unit radius gives speed in cm/s.
    auto* Sphere = NewObject<UParticleModuleLocationPrimitiveSphere>(PS);
    Sphere->SurfaceOnly = true;
    Sphere->Velocity = true;
    Constant(Sphere->StartRadius, 1.f);
    Constant(Sphere->VelocityScale, B.Speed);
    auto* LifeColor = NewObject<UParticleModuleColorOverLife>(PS);
    auto* Tint = NewObject<UDistributionVectorConstant>(LifeColor);
    Tint->Constant = B.RGB;
    LifeColor->ColorOverLife.Distribution = Tint;
    auto* Fade = NewObject<UDistributionFloatConstantCurve>(LifeColor);
    Fade->ConstantCurve.AddPoint(0.f, 1.f);
    Fade->ConstantCurve.AddPoint(1.f, 0.f);
    LifeColor->AlphaOverLife.Distribution = Fade;
    LOD->Modules.Append({Life, Size, Sphere, LifeColor});
    PS->SetupLODValidity();
    PS->UpdateAllModuleLists();
    PS->PostEditChange();
    return Save(PS);
}

static bool CheckBurst(UParticleSystem* PS, UMaterial* M, const FBurst& B)
{
    if (!PS->bAutoDeactivate || PS->IsLooping() || PS->IsImmortal() || PS->WillBecomeZombie() ||
        PS->Emitters.Num() != 1 || !Cast<UParticleSpriteEmitter>(PS->Emitters[0]) ||
        PS->Emitters[0]->LODLevels.Num() != 1) return false;
    auto* LOD = PS->Emitters[0]->LODLevels[0];
    if (!LOD || !LOD->bEnabled || LOD->Modules.Num() != 4 || LOD->TypeDataModule) return false;
    auto* Required = LOD->RequiredModule;
    auto* Spawn = LOD->SpawnModule;
    if (!Required || !Required->bEnabled || Required->Material != M || Required->bUseLocalSpace ||
        Required->EmitterLoops != 1 || Required->EmitterDuration != B.Lifetime || !Required->bKillOnCompleted ||
        !Required->bKillOnDeactivate || !Spawn || !Spawn->bEnabled || Spawn->Rate.GetValue() != 0.f ||
        Spawn->ParticleBurstMethod != EPBM_Instant || Spawn->BurstList.Num() != 1 ||
        Spawn->BurstList[0].Count != B.Count || Spawn->BurstList[0].CountLow >= 0 || Spawn->BurstList[0].Time != 0.f) return false;
    for (auto* Module : LOD->Modules)
        if (!Module || !Module->bEnabled || Module->LODValidity != 1) return false;
    auto* Life = Cast<UParticleModuleLifetime>(LOD->Modules[0]);
    auto* Size = Cast<UParticleModuleSize>(LOD->Modules[1]);
    auto* Sphere = Cast<UParticleModuleLocationPrimitiveSphere>(LOD->Modules[2]);
    auto* LifeColor = Cast<UParticleModuleColorOverLife>(LOD->Modules[3]);
    if (!Life || !Size || !Sphere || !LifeColor) return false;
    auto* Seconds = Cast<UDistributionFloatUniform>(Life->Lifetime.Distribution);
    auto* Diameter = Cast<UDistributionVectorUniform>(Size->StartSize.Distribution);
    return Seconds && Seconds->Min == B.Lifetime && Seconds->Max == B.Lifetime && Diameter &&
        Diameter->Min == FVector(B.Size) && Diameter->Max == FVector(B.Size) && Sphere->SurfaceOnly && Sphere->Velocity &&
        Sphere->StartRadius.GetValue() == 1.f && Sphere->VelocityScale.GetValue() == B.Speed &&
        LifeColor->ColorOverLife.GetValue().Equals(B.RGB) && FMath::IsNearlyEqual(LifeColor->AlphaOverLife.GetValue(0.f), 1.f) &&
        FMath::IsNearlyZero(LifeColor->AlphaOverLife.GetValue(1.f));
}
}

bool Effects(FRecipe& R, bool Verify)
{
    for (const TCHAR* Key : {TEXT("material"), TEXT("particles"), TEXT("sound")})
        if (R.Data->HasField(Key) && !R.Data->HasTypedField<EJson::Object>(Key)) return false;
    if (R.Data->HasField(TEXT("sound")) && !R.Cue) return false;
    // A direct commandlet run must not build a variable read for an absent action state.
    for (const TCHAR* Key : {TEXT("particles"), TEXT("sound")})
    {
        if (!R.Data->HasField(Key)) continue;
        const auto& Config = R.Data->GetObjectField(Key);
        if (!Config->HasField(TEXT("trigger"))) continue;
        FString Event;
        if (!Config->TryGetStringField(TEXT("trigger"), Event) || (Event != TEXT("fire") && Event != TEXT("action")) ||
            (Event == TEXT("action") && R.Data->HasField(TEXT("equipment")) && !R.Clip)) return false;
    }
    if (R.Data->HasField(TEXT("material")))
    {
        R.Material = FX::Asset<UMaterial>(R, TEXT("M_Surface"), Verify);
        if (!R.Material || !FX::Surface(R, *R.Data->GetObjectField(TEXT("material")), {R.Material, Verify}))
        {
            UE_LOG(LogTemp, Error, TEXT("Presentation: invalid M_Surface graph or material.texture (8-bit PNG, up to 8192 per side)"));
            return false;
        }
        if (!Verify)
        {
            R.Material->PostEditChange();
            if (!Save(R.Material)) return false;
        }
    }
    if (R.Data->HasField(TEXT("particles")))
    {
        FX::FBurst B;
        if (!B.Read(*R.Data->GetObjectField(TEXT("particles")))) return false;
        auto* Sprite = FX::Asset<UMaterial>(R, TEXT("M_Sprite"), Verify);
        R.Particles = FX::Asset<UParticleSystem>(R, TEXT("P_Burst"), Verify);
        if (!Sprite || !R.Particles || !FX::Sprite({Sprite, Verify})) return false;
        if (!Verify)
        {
            Sprite->PostEditChange();
            if (!Save(Sprite) || !FX::Burst(R.Particles, Sprite, B)) return false;
        }
        if (!FX::CheckBurst(R.Particles, Sprite, B))
        {
            UE_LOG(LogTemp, Error, TEXT("Presentation: invalid P_Burst lifecycle, sprite or distributions"));
            return false;
        }
    }
    return true;
}
}
