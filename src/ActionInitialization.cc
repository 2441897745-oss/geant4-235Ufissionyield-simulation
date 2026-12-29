//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#include "ActionInitialization.hh"
#include "PrimaryGeneratorAction.hh"
#include "RunAction.hh"
#include "EventAction.hh"
#include "SteppingAction.hh"
#include "TrackingAction.hh"

void ActionInitialization::BuildForMaster() const {
    // 主线程只需要 RunAction（用于合并/输出）
    SetUserAction(new RunAction());
}

void ActionInitialization::Build() const {
    // worker 线程：源 + 统计动作
    auto* runAction = new RunAction();
    SetUserAction(runAction);
    SetUserAction(new PrimaryGeneratorAction());
    SetUserAction(new EventAction());
    SetUserAction(new SteppingAction(runAction));
    SetUserAction(new TrackingAction(runAction));
}

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......