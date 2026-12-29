//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#ifndef RunAction_h
#define RunAction_h 1
#include "G4UserRunAction.hh"
#include "G4Run.hh"
#include <map>
#include <utility>

class RunAction : public G4UserRunAction {
public:
    RunAction() = default;
    ~RunAction() override = default;
    void BeginOfRunAction(const G4Run*) override;
    void EndOfRunAction(const G4Run*) override;

    // 初级(独立)碎片
    void AddPrimary(int Z, int A) { fPrimaryMap[{Z, A}]++; }
    // 衰变链经过的核素(累积产额)
    void AddChainMember(int Z, int A) { fChainMap[{Z, A}]++; }
    // 衰变链末端核素(稳定/长寿命)
    void AddChainEnd(int Z, int A) { fEndMap[{Z, A}]++; }
    // 统计裂变反应次数
    void CountFission() { fNFission++; }

    // 由 worker 线程把局部统计并入主线程 (调用方需加锁)
    void Merge(const RunAction& other);

private:
    void WriteResults(long nEvents) const;

    std::map<std::pair<int, int>, long> fPrimaryMap;
    std::map<std::pair<int, int>, long> fChainMap;
    std::map<std::pair<int, int>, long> fEndMap;
    long fNFission = 0;
};
#endif

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......