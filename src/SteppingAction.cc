//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#include "SteppingAction.hh"
#include "RunAction.hh"
#include "FissionLog.hh"
#include "G4Step.hh"
#include "G4VProcess.hh"
#include "G4Track.hh"
#include "G4RunManager.hh"
#include "G4Event.hh"
#include "G4SystemOfUnits.hh"

SteppingAction::SteppingAction(RunAction* runAction) : fRunAction(runAction) {}

void SteppingAction::UserSteppingAction(const G4Step* step) {
    auto* post = step->GetPostStepPoint();
    if (post == nullptr) return;
    auto* proc = post->GetProcessDefinedStep();
    if (proc == nullptr) return;
    // 每发生一次裂变反应(过程名 nFission)计数一次
    if (proc->GetProcessName().find("Fission") == std::string::npos) return;

    fRunAction->CountFission();

    if (!FissionLog::Get().enabled) return;
    auto* event = G4RunManager::GetRunManager()->GetCurrentEvent();
    if (event == nullptr || !FissionLog::Enabled(event->GetEventID())) return;

    auto* track = step->GetTrack();
    auto* pre = step->GetPreStepPoint();
    G4cout << "[FISSION] event=" << event->GetEventID()
           << " trackID=" << track->GetTrackID()
           << " process=" << proc->GetProcessName()
           << " neutron Ekin=" << pre->GetKineticEnergy() / eV << " eV"
           << " pos=" << pre->GetPosition() / mm << " mm" << G4endl;

    auto* secs = step->GetSecondaryInCurrentStep();
    if (secs == nullptr) return;
    for (const auto* sec : *secs) {
        auto* def = sec->GetDefinition();
        G4cout << "   [FISSION secondary] " << def->GetParticleName()
               << " Z=" << def->GetAtomicNumber() << " A=" << def->GetAtomicMass()
               << " Ekin=" << sec->GetKineticEnergy() / MeV << " MeV" << G4endl;
    }
}

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......