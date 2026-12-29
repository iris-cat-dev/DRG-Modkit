#include "Presentation/Presentation.h"
#include "Engine/StaticMesh.h"
#include "Engine/Texture2D.h"
#include "IImageWrapper.h"
#include "IImageWrapperModule.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "StaticMeshResources.h"
#include "UObject/Package.h"

namespace DRGPresentation
{
namespace Gallery
{
constexpr int32 Width = 512, Height = 256;

// Transparent art uses alpha, opaque masks use white-on-black luminance. Fit without stretching.
static bool ReadMask(const FString& Source, TArray<FColor>& Pixels)
{
    auto& Module = FModuleManager::LoadModuleChecked<IImageWrapperModule>("ImageWrapper");
    auto Image = Module.CreateImageWrapper(EImageFormat::PNG);
    TArray<uint8> File;
    if (!Image || !FFileHelper::LoadFileToArray(File, *Source) || !File.Num() ||
        !Image->SetCompressed(File.GetData(), File.Num())) return false;
    const int32 W = Image->GetWidth(), H = Image->GetHeight();
    TArray64<uint8> RGBA;
    // UE 4.27's PNG wrapper can assert when asked to strip 16-bit input. Decode at native
    // depth and keep the high byte of each host-order sample for the UI's 8-bit masks.
    const int32 Depth = Image->GetBitDepth() == 16 ? 16 : 8;
    if (W <= 0 || H <= 0 || W > 8192 || H > 8192 || !Image->GetRaw(ERGBFormat::RGBA, Depth, RGBA) ||
        RGBA.Num() != 4 * W * H * (Depth / 8)) return false;
    if (Depth == 16)
    {
        for (int32 I = 0; I < 4 * W * H; ++I) RGBA[I] = RGBA[2 * I + (PLATFORM_LITTLE_ENDIAN ? 1 : 0)];
        RGBA.SetNum(4 * W * H, false);
    }
    bool Alpha = false;
    for (int32 I = 3; I < RGBA.Num(); I += 4)
        if (RGBA[I] != 255) { Alpha = true; break; }
    const float Fit = FMath::Min(float(Width) / W, float(Height) / H);
    const int32 OutW = FMath::Max(1, FMath::RoundToInt(W * Fit));
    const int32 OutH = FMath::Max(1, FMath::RoundToInt(H * Fit));
    for (int32 Y = 0; Y < OutH; ++Y)
    {
        const int32 Top = Y * H / OutH, Bottom = FMath::Max(Top + 1, (Y + 1) * H / OutH);
        const int32 Start = (Y + (Height - OutH) / 2) * Width + (Width - OutW) / 2;
        for (int32 X = 0; X < OutW; ++X)
        {
            const int32 Left = X * W / OutW, Right = FMath::Max(Left + 1, (X + 1) * W / OutW);
            int32 Sum = 0;
            for (int32 Row = Top; Row < Bottom; ++Row)
                for (int32 Col = Left; Col < Right; ++Col)
                {
                    const uint8* P = RGBA.GetData() + (Row * W + Col) * 4;
                    Sum += Alpha ? P[3] : (54 * P[0] + 183 * P[1] + 19 * P[2] + 128) >> 8;
                }
            Pixels[Start + X].A = static_cast<uint8>(Sum / ((Right - Left) * (Bottom - Top)));
        }
    }
    return true;
}

// Orthographic silhouette, sampled at 2x in both axes. No renderer, scene lights or GPU required.
static void Triangle(FVector2D A, FVector2D B, FVector2D C, TArray<uint8>& Mask)
{
    if (A.Y > B.Y) Swap(A, B);
    if (B.Y > C.Y) Swap(B, C);
    if (A.Y > B.Y) Swap(A, B);
    auto Pixel = [](float V, int32 Limit) { return FMath::Clamp(FMath::CeilToInt(V - .5f), 0, Limit); };
    auto Edge = [](const FVector2D& P, const FVector2D& Q, float Y)
    {
        return P.X + (Q.X - P.X) * ((Y - P.Y) / (Q.Y - P.Y));
    };
    const int32 End = Pixel(C.Y, Height * 2);
    for (int32 Row = Pixel(A.Y, Height * 2); Row < End; ++Row)
    {
        const float Y = Row + .5f;
        int32 X0 = Pixel(Edge(A, C, Y), Width * 2);
        int32 X1 = Pixel(Y < B.Y ? Edge(A, B, Y) : Edge(B, C, Y), Width * 2);
        if (X0 > X1) Swap(X0, X1);
        if (X0 < X1) FMemory::Memset(Mask.GetData() + Row * Width * 2 + X0, 255, X1 - X0);
    }
}

static bool Project(UStaticMesh* Mesh, TArray<FColor>& Pixels)
{
    const auto* Data = Mesh ? Mesh->GetRenderData() : nullptr;
    if (!Data || !Data->LODResources.Num()) return false;
    const auto& LOD = Data->LODResources[0];
    const auto& Positions = LOD.VertexBuffers.PositionVertexBuffer;
    const auto Indices = LOD.IndexBuffer.GetArrayView();
    if (Indices.Num() < 3 || Indices.Num() % 3 || !Positions.GetNumVertices()) return false;
    // Pick the view with the greatest projected triangle area, including for flat, tilted models.
    FVector Area = FVector::ZeroVector;
    for (int32 I = 0; I < Indices.Num(); I += 3)
    {
        const auto& A = Positions.VertexPosition(Indices[I]);
        Area += FVector::CrossProduct(Positions.VertexPosition(Indices[I + 1]) - A,
            Positions.VertexPosition(Indices[I + 2]) - A).GetAbs();
    }
    int32 Depth = Area.X > Area.Y ? 0 : 1;
    if (Area.Z > Area[Depth]) Depth = 2;
    int32 XAxis = Depth == 0 ? 1 : 0, YAxis = Depth == 2 ? 1 : 2;
    const auto Bounds = Mesh->GetBounds();
    const FVector Extent = Bounds.BoxExtent;
    if (Extent[XAxis] < Extent[YAxis]) Swap(XAxis, YAxis);
    if (Area[Depth] <= 0.f || Extent[YAxis] <= 0.f) return false;
    const float Fit = .9f * FMath::Min(Width / Extent[XAxis], Height / Extent[YAxis]);
    TArray<FVector2D> Points;
    Points.Reserve(Positions.GetNumVertices());
    for (uint32 I = 0; I < Positions.GetNumVertices(); ++I)
    {
        const FVector P = Positions.VertexPosition(I) - Bounds.Origin;
        Points.Emplace(Width + P[XAxis] * Fit, Height - P[YAxis] * Fit);
    }
    TArray<uint8> Mask;
    Mask.SetNumZeroed(4 * Width * Height);
    for (int32 I = 0; I < Indices.Num(); I += 3)
        Triangle(Points[Indices[I]], Points[Indices[I + 1]], Points[Indices[I + 2]], Mask);
    for (int32 Y = 0; Y < Height; ++Y)
        for (int32 X = 0; X < Width; ++X)
        {
            const int32 I = Y * 4 * Width + X * 2;
            Pixels[Y * Width + X].A = static_cast<uint8>((Mask[I] + Mask[I + 1] + Mask[I + 2 * Width] + Mask[I + 2 * Width + 1] + 2) / 4);
        }
    return true;
}

// Subtract a three-pixel erosion. Both native layers are tinted independently and share the same edge.
static void InnerBorder(TArray<FColor>& Pixels)
{
    constexpr int32 Radius = 3;
    TArray<uint8> Horizontal;
    Horizontal.SetNumZeroed(Width * Height);
    for (int32 Y = 0; Y < Height; ++Y)
        for (int32 X = Radius; X < Width - Radius; ++X)
        {
            const int32 I = Y * Width + X;
            uint8 Value = Pixels[I].A;
            for (int32 D = 1; D <= Radius && Value; ++D)
                Value = FMath::Min3(Value, Pixels[I - D].A, Pixels[I + D].A);
            Horizontal[I] = Value;
        }
    for (int32 I = Radius * Width; I < (Height - Radius) * Width; ++I)
    {
        uint8 Value = Horizontal[I];
        for (int32 D = 1; D <= Radius && Value; ++D)
            Value = FMath::Min3(Value, Horizontal[I - D * Width], Horizontal[I + D * Width]);
        Pixels[I].A -= Value;
    }
}

static bool Texture(const FString& Path, const TArray<FColor>& Pixels, bool Verify)
{
    const FString Leaf = FPackageName::GetLongPackageAssetName(Path);
    const auto* Bytes = reinterpret_cast<const uint8*>(Pixels.GetData());
    if (Verify)
    {
        const FString Object = Path + TEXT(".") + Leaf;
        auto* Icon = LoadObject<UTexture2D>(nullptr, *Object, nullptr, LOAD_NoRedirects);
        TArray64<uint8> Saved;
        return Icon && Icon->GetPathName().Equals(Object, ESearchCase::CaseSensitive) &&
            Icon->LODGroup == TEXTUREGROUP_UI && Icon->CompressionSettings == TC_EditorIcon &&
            Icon->MipGenSettings == TMGS_SimpleAverage && Icon->AddressX == TA_Clamp && Icon->AddressY == TA_Clamp &&
            Icon->SRGB && Icon->Source.GetSizeX() == Width && Icon->Source.GetSizeY() == Height &&
            Icon->Source.GetFormat() == TSF_BGRA8 && Icon->Source.GetMipData(Saved, 0) &&
            Saved.Num() == Width * Height * 4 && !FMemory::Memcmp(Saved.GetData(), Bytes, Saved.Num());
    }
    auto* Icon = NewObject<UTexture2D>(CreatePackage(*Path), *Leaf, RF_Public | RF_Standalone);
    Icon->Source.Init(Width, Height, 1, 1, TSF_BGRA8, Bytes);
    Icon->LODGroup = TEXTUREGROUP_UI;
    Icon->CompressionSettings = TC_EditorIcon;
    Icon->MipGenSettings = TMGS_SimpleAverage;
    Icon->AddressX = Icon->AddressY = TA_Clamp;
    Icon->SRGB = true;
    Icon->PostEditChange();
    return Save(Icon);
}

bool GearIcons(const FRecipe& R, const FString& Full, const FString& Border, const FString& Source, bool Verify)
{
    TArray<FColor> Pixels;
    Pixels.Init(FColor(255, 255, 255, 0), Width * Height);
    if (!(Source.IsEmpty() ? Project(R.Model, Pixels) : ReadMask(Source, Pixels)) ||
        !Pixels.ContainsByPredicate([](const FColor& Color) { return Color.A > 0; })) return false;
    if (!Texture(Full, Pixels, Verify)) return false;
    InnerBorder(Pixels);
    return Texture(Border, Pixels, Verify);
}
}
}
