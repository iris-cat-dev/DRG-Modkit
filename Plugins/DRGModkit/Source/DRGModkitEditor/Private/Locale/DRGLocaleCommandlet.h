#pragma once

#include "CoreMinimal.h"
#include "Commandlets/Commandlet.h"
#include "DRGLocaleCommandlet.generated.h"

UCLASS()
class UDRGLocaleCommandlet final : public UCommandlet
{
    GENERATED_BODY()
public:
    virtual int32 Main(const FString& Params) override;
};
