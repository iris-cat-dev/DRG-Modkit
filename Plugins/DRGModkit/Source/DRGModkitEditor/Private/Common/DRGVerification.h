#pragma once

#include "CoreMinimal.h"
#include "Commandlets/Commandlet.h"
#include <initializer_list>
#include "DRGVerification.generated.h"

namespace DRGVerification
{
struct Check
{
    const TCHAR* Name;
    bool Passed;
};

// Call once after exercising the loaded assets; return nonzero if this returns false.
// A direct run without the acceptance nonce evaluates checks but publishes no proof.
bool Write(const FString& Params, const FString& ModId, std::initializer_list<Check> Checks);
}

// Never pass a recipe-supplied name to UE's general -run dispatcher.
UCLASS()
class UDRGVerificationCommandlet final : public UCommandlet
{
    GENERATED_BODY()
public:
    virtual int32 Main(const FString& Params) override;
};

// Isolated manual-recipe example for the SDK's QAHits fixture.
UCLASS(meta=(DRGVerification="true"))
class UDRGCheckHitsCommandlet final : public UCommandlet
{
    GENERATED_BODY()
public:
    virtual int32 Main(const FString& Params) override;
};
