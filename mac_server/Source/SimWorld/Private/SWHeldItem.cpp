#include "SWHeldItem.h"

#include "Components/PointLightComponent.h"
#include "Components/SceneComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Materials/MaterialInterface.h"
#include "SWCommon.h"
#include "UObject/ConstructorHelpers.h"

namespace
{
const FLinearColor GunMetal(0.012f, 0.012f, 0.015f);
const FLinearColor Polymer(0.022f, 0.022f, 0.024f);
const FLinearColor Steel(0.11f, 0.11f, 0.12f);
const FLinearColor SightDot(0.85f, 0.85f, 0.8f);
const FLinearColor PhoneBlack(0.01f, 0.01f, 0.012f);
const FLinearColor PhoneScreen(0.05f, 0.09f, 0.16f);
}

ASWHeldItem::ASWHeldItem()
{
	PrimaryActorTick.bCanEverTick = true;
	Root = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
	Root->SetMobility(EComponentMobility::Movable);
	RootComponent = Root;

	Light = CreateDefaultSubobject<UPointLightComponent>(TEXT("Flash"));
	Light->SetupAttachment(Root);
	Light->SetMobility(EComponentMobility::Movable);
	Light->SetIntensityUnits(ELightUnits::Candelas);
	Light->SetAttenuationRadius(350.f);
	Light->SetCastShadows(false);
	Light->SetVisibility(false);

	static ConstructorHelpers::FObjectFinder<UMaterialInterface> Emissive(TEXT("/Engine/EngineMaterials/EmissiveMeshMaterial.EmissiveMeshMaterial"));
	EmissiveMaterial = Emissive.Object;
}

bool ASWHeldItem::IsKnownKind(const FString& Kind)
{
	return Kind.Equals(TEXT("pistol"), ESearchCase::IgnoreCase) || Kind.Equals(TEXT("phone"), ESearchCase::IgnoreCase);
}

void ASWHeldItem::Build(const FString& NewKind)
{
	Kind = NewKind.ToLower();
	FLinearColor FlashColor;
	FVector SparkSize;
	if (Kind == TEXT("pistol"))
	{
		// A service pistol the size and outline of a Glock 17 (20 cm long, 14 cm tall, 3 cm wide): the grip in the palm,
		// raked back, the frame and the slide above and ahead of it, a trigger guard, sights, the barrel's steel showing
		// at the ejection port and the muzzle. Seen from an arm's length in the holder's own eyes it has to read as a
		// pistol, not as two blocks.
		auto Part = [this](ESWShape Shape, const FVector& Center, const FVector& Size, const FLinearColor& Color, float Pitch = 0.f)
		{
			SW::AddShape(this, Root, Shape, Center, Size, Color, false)->SetRelativeRotation(FRotator(Pitch, 0.f, 0.f));
		};
		constexpr float Rake = -18.f; // the grip's lower end sits behind its upper end
		Part(ESWShape::Box, FVector(-1.2, 0.0, -0.8), FVector(4.8, 2.9, 10.4), Polymer, Rake);   // grip
		Part(ESWShape::Box, FVector(-2.9, 0.0, -6.0), FVector(5.4, 3.1, 0.8), Polymer, Rake);    // magazine floor plate
		Part(ESWShape::Box, FVector(4.6, 0.0, 4.7), FVector(17.4, 2.8, 1.9), Polymer);           // frame
		Part(ESWShape::Box, FVector(5.2, 0.0, 6.8), FVector(19.0, 2.6, 2.5), GunMetal);          // slide
		Part(ESWShape::Box, FVector(5.0, 0.0, 0.9), FVector(5.2, 1.4, 0.5), Polymer);            // trigger guard, under
		Part(ESWShape::Box, FVector(7.4, 0.0, 2.4), FVector(0.6, 1.4, 3.4), Polymer);            // trigger guard, front
		Part(ESWShape::Box, FVector(4.0, 0.0, 2.6), FVector(0.5, 0.7, 2.2), GunMetal, 15.f);     // trigger
		Part(ESWShape::Box, FVector(-3.4, 0.75, 8.3), FVector(1.0, 0.7, 0.55), GunMetal);        // rear sight, right post
		Part(ESWShape::Box, FVector(-3.4, -0.75, 8.3), FVector(1.0, 0.7, 0.55), GunMetal);       // rear sight, left post
		Part(ESWShape::Box, FVector(13.9, 0.0, 8.3), FVector(0.6, 0.5, 0.55), GunMetal);         // front sight
		Part(ESWShape::Box, FVector(-3.92, 0.75, 8.33), FVector(0.06, 0.3, 0.3), SightDot);      // the three white dots
		Part(ESWShape::Box, FVector(-3.92, -0.75, 8.33), FVector(0.06, 0.3, 0.3), SightDot);     // the holder lines up
		Part(ESWShape::Box, FVector(13.58, 0.0, 8.33), FVector(0.06, 0.3, 0.3), SightDot);
		Part(ESWShape::Box, FVector(5.6, 0.75, 7.6), FVector(3.6, 1.2, 1.0), Steel);             // barrel hood at the port
		Part(ESWShape::Cylinder, FVector(14.75, 0.0, 7.0), FVector(1.3, 1.3, 0.3), Steel, 90.f); // muzzle
		Muzzle = FVector(15.0, 0.0, 7.0);
		PalmDepth = 2.6f;
		FlashColor = FLinearColor(1.f, 0.72f, 0.32f);
		SparkSize = FVector(16.0, 9.0, 9.0);
		Light->SetIntensity(16.f); // the sun here is about 10 lux, so this is a strong flash an arm's length away
	}
	else
	{
		// Held upright, its back to the forearm's direction: a thin slab with a screen on the holder's side.
		SW::AddShape(this, Root, ESWShape::Box, FVector(2.0, 0.0, 4.5), FVector(0.9, 7.4, 15.2), PhoneBlack, false);
		SW::AddShape(this, Root, ESWShape::Box, FVector(1.5, 0.0, 4.5), FVector(0.2, 6.6, 14.0), PhoneScreen, false);
		Muzzle = FVector(2.8, 2.2, 10.5); // the camera light, on the back near the top
		PalmDepth = 1.4f;
		FlashColor = FLinearColor(0.92f, 0.96f, 1.f);
		SparkSize = FVector(1.2, 1.6, 1.6);
		Light->SetIntensity(3.f);
	}
	Light->SetLightColor(FlashColor);
	Light->SetRelativeLocation(Muzzle + FVector(6.0, 0.0, 0.0));

	Spark = SW::AddShape(this, Root, ESWShape::Sphere, Muzzle + FVector(SparkSize.X * 0.4, 0.0, 0.0), SparkSize, FlashColor, false);
	if (EmissiveMaterial)
	{
		UMaterialInstanceDynamic* Glow = UMaterialInstanceDynamic::Create(EmissiveMaterial, Spark);
		Glow->SetVectorParameterValue(TEXT("Color"), FlashColor * 40.f);
		Spark->SetMaterial(0, Glow);
	}
	Spark->SetCastShadow(false);
	Spark->SetVisibility(false);
}

void ASWHeldItem::Flash(float Seconds)
{
	FlashLeft = FMath::Max(0.f, Seconds);
	const bool bOn = FlashLeft > 0.f;
	FlashCount += bOn ? 1 : 0;
	Light->SetVisibility(bOn);
	if (Spark)
	{
		Spark->SetVisibility(bOn);
	}
}

FVector ASWHeldItem::GetMuzzleWorldLocation() const
{
	return GetActorTransform().TransformPosition(Muzzle);
}

void ASWHeldItem::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	if (FlashLeft > 0.f)
	{
		FlashLeft -= DeltaSeconds;
		if (FlashLeft <= 0.f)
		{
			FlashLeft = 0.f;
			Light->SetVisibility(false);
			if (Spark)
			{
				Spark->SetVisibility(false);
			}
		}
	}
}
