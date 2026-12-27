#pragma once

#include "CoreMinimal.h"
#include "Commandlets/Commandlet.h"
#include "DRGHudCommandlet.generated.h"

UCLASS()
class UDRGHudCommandlet final : public UCommandlet
{
    GENERATED_BODY()
public:
    virtual int32 Main(const FString& Params) override;
};
