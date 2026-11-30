#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "SWHeldItem.generated.h"

class UMaterialInterface;
class UPointLightComponent;
class UStaticMeshComponent;

/**
 * Something a person holds for a staged scene (docs/STAGE.md): a pistol or a phone, built from basic shapes.
 * `vbp <person> Hold <kind>` spawns one named `<person>_Held` and attaches it to the hand bone; it is its own
 * actor so the object mask gives it its own colour and a label can name it.
 *
 * Local frame: +X is the way the forearm points (the barrel, the top edge of the phone), +Z is the item's top.
 * The origin sits in the palm.
 */
UCLASS()
class SIMWORLD_API ASWHeldItem : public AActor
{
	GENERATED_BODY()

public:
	ASWHeldItem();

	static bool IsKnownKind(const FString& Kind);
	/** Builds the shapes for Kind ("pistol" | "phone"). Call once, right after spawning. */
	void Build(const FString& NewKind);
	const FString& GetKind() const { return Kind; }

	/** Lights the flash for Seconds: the muzzle flash of the pistol, the camera light of the phone. */
	void Flash(float Seconds);
	bool IsFlashing() const { return FlashLeft > 0.f; }
	/** How many times Flash was called (tests, capture sidecars). */
	int32 GetFlashCount() const { return FlashCount; }
	FVector GetMuzzleWorldLocation() const;
	/** How far off the hand's bones, toward the palm, the item's origin sits (cm): half the hand plus half the item. */
	float GetPalmDepth() const { return PalmDepth; }

	virtual void Tick(float DeltaSeconds) override;

protected:
	UPROPERTY(VisibleAnywhere, Category = "SimWorld")
	TObjectPtr<USceneComponent> Root;

	UPROPERTY(VisibleAnywhere, Category = "SimWorld")
	TObjectPtr<UPointLightComponent> Light;

	/** The bright shape of the flash itself; hidden except while flashing. */
	UPROPERTY(Transient)
	TObjectPtr<UStaticMeshComponent> Spark;

	/** Unlit engine material for the spark, referenced from the class so a packaged build cooks it. */
	UPROPERTY()
	TObjectPtr<UMaterialInterface> EmissiveMaterial;

private:
	FString Kind;
	FVector Muzzle = FVector::ZeroVector; // local, cm
	float PalmDepth = 0.f;
	float FlashLeft = 0.f;
	int32 FlashCount = 0;
};
