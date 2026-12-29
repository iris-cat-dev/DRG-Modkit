#include "DRGPresentationCommandlet.h"
#include "Presentation.h"
#include "FindInBlueprintManager.h"

DEFINE_LOG_CATEGORY_STATIC(LogDRGPresentation, Log, All);

int32 UDRGPresentationCommandlet::Main(const FString& Params)
{
    using namespace DRGPresentation;
    FRecipe R;
    if (!ReadRecipe(R, Params, TEXT("presentation")))
    {
        UE_LOG(LogDRGPresentation, Error, TEXT("Expected -ModId=<id> and a presentation recipe"));
        return 1;
    }
    FFindInBlueprintSearchManager::Get();
    const bool Verify = FParse::Param(*Params, TEXT("Verify"));
    const bool Sources = R.Data->HasField(TEXT("audio")) || R.Data->HasField(TEXT("model"));
    const TCHAR* Failed = nullptr;
    if (Sources && !Media(R, Verify)) Failed = TEXT("media");
    else if (!Animation(R, Verify)) Failed = TEXT("animation");
    else if (!Effects(R, Verify)) Failed = TEXT("effects");
    else if (!Preview(R, Verify)) Failed = TEXT("preview");
    else if (!Runtime(R, Verify)) Failed = TEXT("runtime");
    if (Failed)
    {
        UE_LOG(LogDRGPresentation, Error, TEXT("%s: %s failed during %s"), *R.Id, Failed, Verify ? TEXT("reload") : TEXT("generation"));
        return 1;
    }
    UE_LOG(LogDRGPresentation, Display, TEXT("%s %s"), Verify ? TEXT("DRG_PRESENTATION_OK") : TEXT("DRG_PRESENTATION_GENERATED"), *R.Id);
    return 0;
}
