//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#include "TrackingAction.hh"
#include "RunAction.hh"
#include "FissionLog.hh"
#include "G4Track.hh"
#include "G4Step.hh"
#include "G4VProcess.hh"
#include "G4ParticleDefinition.hh"
#include "G4RunManager.hh"
#include "G4Event.hh"
#include "G4SystemOfUnits.hh"

namespace {
G4int CurrentEventID() {
    auto* event = G4RunManager::GetRunManager()->GetCurrentEvent();
    return (event != nullptr) ? event->GetEventID() : -1;
}
bool LogThisEvent() {
    if (!FissionLog::Get().enabled) return false;
    auto* event = G4RunManager::GetRunManager()->GetCurrentEvent();
    return (event != nullptr) && FissionLog::Enabled(event->GetEventID());
}
}  // namespace

TrackingAction::TrackingAction(RunAction* runAction) : fRunAction(runAction) {}

void TrackingAction::PreUserTrackingAction(const G4Track* track) {
    // 每条初级径迹(parentID==0)开始即新事件，清空上一个事件的标记
    if (track->GetParentID() == 0) {
        fChainRoot.clear();
        fChainNuclides.clear();
        fChainEnded.clear();
    }

    const G4VProcess* creator = track->GetCreatorProcess();
    G4String cname = (creator != nullptr) ? creator->GetProcessName() : "";
    bool isFragment = (cname.find("Fission") != std::string::npos);
    auto parentIt = fChainRoot.find(track->GetParentID());
    bool parentIsFission = (parentIt != fChainRoot.end());

    if (!isFragment && !parentIsFission) return;

    auto* def = track->GetDefinition();
    if (def->GetParticleType() != "nucleus") return;

    // 只标记核素轨迹；β延迟中子等非核素不继承"裂变后代"，避免把后续反应误算进链
    G4int trackID = track->GetTrackID();
    G4int rootID = isFragment ? trackID : parentIt->second;
    fChainRoot[trackID] = rootID;

    int Z = def->GetAtomicNumber();
    int A = def->GetAtomicMass();
    // RDM 退激会为同一 (Z,A) 生成新的核径迹(如衰变到激发态再发射γ),
    // 同一条链里同一核素只应计一次累积产额, 否则会被重复计数
    if (fChainNuclides[rootID].insert({Z, A}).second) {
        fRunAction->AddChainMember(Z, A);   // 链经过的每个核素(含初级碎片)
    }
    if (isFragment) fRunAction->AddPrimary(Z, A);

    if (LogThisEvent()) {
        G4cout << "[CHAIN] event=" << CurrentEventID()
               << " trackID=" << track->GetTrackID()
               << " parentID=" << track->GetParentID()
               << " creator=" << cname
               << " nuclide Z=" << Z << " A=" << A
               << " Ekin=" << track->GetKineticEnergy() / MeV << " MeV"
               << (isFragment ? "  (PRIMARY fragment)" : "  (decay daughter)")
               << G4endl;
    }
}

void TrackingAction::PostUserTrackingAction(const G4Track* track) {
    auto rootIt = fChainRoot.find(track->GetTrackID());
    if (rootIt == fChainRoot.end()) return;

    auto* def = track->GetDefinition();
    if (def->GetParticleType() != "nucleus") return;

    const G4VProcess* endProc = nullptr;
    const G4Step* step = track->GetStep();
    if (step != nullptr) endProc = step->GetPostStepPoint()->GetProcessDefinedStep();

    bool decayed = (endProc != nullptr) &&
                   (endProc->GetProcessName().find("RadioactiveDecay") != std::string::npos);

    // 未被衰变终止 => 衰变链末端(稳定或长寿命核素); 每条链只记一次末端
    if (!decayed && fChainEnded.insert(rootIt->second).second) {
        fRunAction->AddChainEnd(def->GetAtomicNumber(), def->GetAtomicMass());
    }

    if (LogThisEvent()) {
        int Z = def->GetAtomicNumber();
        int A = def->GetAtomicMass();
        G4cout << "[CHAIN] event=" << CurrentEventID()
               << " trackID=" << track->GetTrackID() << " Z=" << Z << " A=" << A;
        if (decayed) {
            G4cout << " -> DECAY(" << endProc->GetProcessName() << ")";
            auto* secs = step->GetSecondaryInCurrentStep();
            if (secs != nullptr) {
                for (const auto* s : *secs) {
                    auto* sd = s->GetDefinition();
                    if (sd->GetParticleType() == "nucleus") {
                        G4cout << " -> daughter Z=" << sd->GetAtomicNumber()
                               << " A=" << sd->GetAtomicMass();
                    }
                }
            }
            G4cout << G4endl;
        } else {
            G4cout << " -> CHAIN END (terminal)" << G4endl;
        }
    }
}

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......
