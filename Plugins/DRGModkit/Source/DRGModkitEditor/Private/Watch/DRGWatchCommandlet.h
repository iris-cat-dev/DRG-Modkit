#pragma once

#include "CoreMinimal.h"
#include "Commandlets/Commandlet.h"
#include "DRGWatchCommandlet.generated.h"

UCLASS()
class UDRGWatchCommandlet final : public UCommandlet
{
    GENERATED_BODY()
public:
    virtual int32 Main(const FString& Params) override;
};
