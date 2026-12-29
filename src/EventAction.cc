//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#include "EventAction.hh"

void EventAction::EndOfEventAction(const G4Event*) {
    // 产额在 TrackingAction/SteppingAction 中按轨迹统计，无需在此处理
}

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......