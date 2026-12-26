#pragma once

#include "CoreMinimal.h"
#include "Commandlets/Commandlet.h"
#include "DRGStarterCommandlet.generated.h"

UCLASS()
class UDRGStarterCommandlet final : public UCommandlet
{
    GENERATED_BODY()
public:
    virtual int32 Main(const FString& Params) override;
};
