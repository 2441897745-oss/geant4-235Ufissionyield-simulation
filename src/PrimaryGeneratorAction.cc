//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#include "PrimaryGeneratorAction.hh"
#include "G4Neutron.hh"
#include "G4SystemOfUnits.hh"
#include "Randomize.hh"
#include "CLHEP/Random/RandGamma.h"
#include "CLHEP/Units/SystemOfUnits.h"
#include <cmath>

PrimaryGeneratorAction::PrimaryGeneratorAction()
    : fKT_MeV(0.0253e-6),   // 0.0253 eV = 2.53e-8 MeV
      fEMax_MeV(1.0),       // 热中子谱截断上限 1 MeV，足够宽
      fSourceRadius_mm(15.0) { // 面源直径 30 mm

    fGun = new G4ParticleGun(1);
    fGun->SetParticleDefinition(G4Neutron::Definition());
    fGun->SetParticleMomentumDirection(G4ThreeVector(0, 0, 1));
}

PrimaryGeneratorAction::~PrimaryGeneratorAction() { delete fGun; }

void PrimaryGeneratorAction::GeneratePrimaries(G4Event* evt) {
    // 麦克斯韦能量谱 f(E) ~ sqrt(E) * exp(-E/kT)
    // 等价于 Gamma(shape=3/2, scale=kT); CLHEP 第二个参数是 rate=1/scale
    double E_MeV = 0.;
    do {
        E_MeV = CLHEP::RandGamma::shoot(1.5, 1.0 / fKT_MeV);
    } while (E_MeV <= 0. || E_MeV > fEMax_MeV); // 截断极端尾部

    // 在 z = -5 mm 的圆面上均匀抽样位置（面源）
    const G4double radius = fSourceRadius_mm * mm;
    const G4double r = radius * std::sqrt(G4UniformRand());
    const G4double phi = CLHEP::twopi * G4UniformRand();
    fGun->SetParticlePosition(
        G4ThreeVector(r * std::cos(phi), r * std::sin(phi), -5. * mm));

    fGun->SetParticleEnergy(E_MeV * MeV);
    fGun->GeneratePrimaryVertex(evt);
}

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......