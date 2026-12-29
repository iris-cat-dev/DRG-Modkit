using UnrealBuildTool;

public class DRGModkitEditor : ModuleRules
{
    public DRGModkitEditor(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PrivateIncludePaths.Add(System.IO.Path.Combine(ModuleDirectory, "Private"));
        PrivateDependencyModuleNames.AddRange(new[] {
            "Core", "CoreUObject", "Engine", "Json", "UnrealEd", "AssetRegistry", "AudioEditor",
            "Kismet", "KismetCompiler", "BlueprintGraph", "UMG", "UMGEditor", "Slate", "SlateCore",
            "RawMesh", "RenderCore", "RHI", "InputCore", "SlateNullRenderer", "SlateRHIRenderer", "ImageWrapper"
        });
    }
}
