//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#ifndef EventAction_h
#define EventAction_h 1
#include "G4UserEventAction.hh"
class EventAction : public G4UserEventAction {
public:
    void EndOfEventAction(const G4Event*) override;
};
#endif

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......