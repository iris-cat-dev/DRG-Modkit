#pragma once

#include "CoreMinimal.h"
#include "Commandlets/Commandlet.h"
#include "DRGPeerCommandlet.generated.h"

UCLASS()
class UDRGPeerCommandlet final : public UCommandlet
{
    GENERATED_BODY()
public:
    virtual int32 Main(const FString& Params) override;
};
