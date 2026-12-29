//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#include "DetectorConstruction.hh"
#include "G4NistManager.hh"
#include "G4Material.hh"
#include "G4Tubs.hh"
#include "G4Box.hh"
#include "G4LogicalVolume.hh"
#include "G4PVPlacement.hh"
#include "G4SystemOfUnits.hh"

G4VPhysicalVolume* DetectorConstruction::Construct() {
    auto* nist = G4NistManager::Instance();
    auto* elU235 = nist->FindOrBuildElement("U"); // 天然U，若需纯235U需用同位素
    // 更精确：直接构建纯 235U 材料
    auto* isoU235 = new G4Isotope("U235", 92, 235, 235.0439 * g/mole);
    auto* elU235Pure = new G4Element("U235", "U235", 1);
    elU235Pure->AddIsotope(isoU235, 1.0);
    auto* matU235 = new G4Material("U235", 19.05 * g/cm3, 1);
    matU235->AddElement(elU235Pure, 1.0);

    // 靶：直径 9 mm，厚度 0.1 mm
    G4double radius = 4.5 * mm;
    G4double halfZ  = 0.05 * mm;
    auto* solidTarget = new G4Tubs("Target", 0., radius, halfZ, 0., 360.*deg);
    auto* logicTarget = new G4LogicalVolume(solidTarget, matU235, "Target");

    // 世界: 需要包住靶和入射粒子起点(z=-1mm)，否则会触发 "Primary vertex outside of the world"
    auto* solidWorld = new G4Box("World", 5.*cm, 5.*cm, 5.*cm);
    auto* logicWorld = new G4LogicalVolume(solidWorld, nist->FindOrBuildMaterial("G4_Galactic"), "World");
    auto* physWorld = new G4PVPlacement(nullptr, G4ThreeVector(), logicWorld, "World", nullptr, false, 0);

    new G4PVPlacement(nullptr, G4ThreeVector(), logicTarget, "Target", logicWorld, false, 0);
    return physWorld;
}

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......