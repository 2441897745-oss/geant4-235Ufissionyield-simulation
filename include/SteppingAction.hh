//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#ifndef SteppingAction_h

#define SteppingAction_h 1

#include "G4UserSteppingAction.hh"

class RunAction;

class SteppingAction : public G4UserSteppingAction {
public:
    explicit SteppingAction(RunAction* runAction);
    void UserSteppingAction(const G4Step*) override;

private:
    RunAction* fRunAction;
};
#endif

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......
