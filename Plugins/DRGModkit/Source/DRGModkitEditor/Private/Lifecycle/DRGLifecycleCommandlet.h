#pragma once

#include "CoreMinimal.h"
#include "Commandlets/Commandlet.h"
#include "DRGLifecycleCommandlet.generated.h"

// Runs only the disposable QAWatch fixture created by Tools/tests/probes.py.
UCLASS()
class UDRGLifecycleCommandlet final : public UCommandlet
{
    GENERATED_BODY()
public:
    virtual int32 Main(const FString& Params) override;
};
