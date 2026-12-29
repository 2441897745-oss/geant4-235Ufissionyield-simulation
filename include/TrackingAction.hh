//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#ifndef TrackingAction_h
#define TrackingAction_h 1

#include "G4UserTrackingAction.hh"
#include "G4Types.hh"
#include <map>
#include <set>
#include <utility>

class RunAction;

class TrackingAction : public G4UserTrackingAction {
public:
    explicit TrackingAction(RunAction* runAction);
    void PreUserTrackingAction(const G4Track*) override;
    void PostUserTrackingAction(const G4Track*) override;

private:
    RunAction* fRunAction;
    // 裂变链内每条径迹 -> 所属链(初级碎片径迹ID)
    std::map<G4int, G4int> fChainRoot;
    // 每条链已统计过的核素, 避免同一 (Z,A) 被重复计入累积/末端产额
    std::map<G4int, std::set<std::pair<int, int>>> fChainNuclides;
    std::set<G4int> fChainEnded;
};
#endif

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......
