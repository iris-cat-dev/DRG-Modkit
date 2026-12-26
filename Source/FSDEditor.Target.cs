using UnrealBuildTool;

public class FSDEditorTarget : TargetRules {
	public FSDEditorTarget(TargetInfo Target) : base(Target) {
		Type = TargetType.Editor;
		DefaultBuildSettings = BuildSettingsVersion.V2;
		WindowsPlatform.Compiler = WindowsCompiler.VisualStudio2022;
		WindowsPlatform.CompilerVersion = "14.38.33130";
		ExtraModuleNames.AddRange(new string[] {
			"FSD",
			"FSDEngine",
			"FSDSDKEditor",
		});
	}
}
