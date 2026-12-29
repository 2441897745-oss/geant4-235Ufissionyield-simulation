//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#include "RunAction.hh"
#include "G4Run.hh"
#include "G4Threading.hh"
#include "G4AutoLock.hh"
#include "G4MTRunManager.hh"
#include "G4AnalysisManager.hh"
#include <set>
#include <fstream>
#include <iomanip>

namespace {
G4Mutex gMergeMutex = G4MUTEX_INITIALIZER;

void BookNtuples(G4AnalysisManager* am) {
    am->CreateNtuple("nuclides", "Fission product yields per nuclide");
    am->CreateNtupleIColumn("Z");
    am->CreateNtupleIColumn("A");
    am->CreateNtupleDColumn("primary_count");
    am->CreateNtupleDColumn("independent_yield");
    am->CreateNtupleDColumn("chain_member_count");
    am->CreateNtupleDColumn("cumulative_yield");
    am->CreateNtupleDColumn("chain_end_count");
    am->CreateNtupleDColumn("chain_end_yield");
    am->FinishNtuple();

    am->CreateNtuple("mass_chain", "Mass chain yields");
    am->CreateNtupleIColumn("A");
    am->CreateNtupleDColumn("mass_chain_count");
    am->CreateNtupleDColumn("mass_chain_yield");
    am->FinishNtuple();

    am->CreateNtuple("summary", "Run summary");
    am->CreateNtupleDColumn("N_neutron_events");
    am->CreateNtupleDColumn("N_fission");
    am->FinishNtuple();
}
}  // namespace

void RunAction::BeginOfRunAction(const G4Run*) {
    fPrimaryMap.clear();
    fChainMap.clear();
    fEndMap.clear();
    fNFission = 0;

    if (G4Threading::IsMasterThread()) {
        auto* am = G4AnalysisManager::Instance();
        am->SetDefaultFileType("root");
        am->SetVerboseLevel(0);
        static bool booked = false;
        if (!booked) {
            BookNtuples(am);
            booked = true;
        }
        am->OpenFile("fission_yield");
    }
}

void RunAction::Merge(const RunAction& other) {
    for (const auto& kv : other.fPrimaryMap) fPrimaryMap[kv.first] += kv.second;
    for (const auto& kv : other.fChainMap) fChainMap[kv.first] += kv.second;
    for (const auto& kv : other.fEndMap) fEndMap[kv.first] += kv.second;
    fNFission += other.fNFission;
}

void RunAction::WriteResults(long nEvents) const {
    const double norm = (fNFission > 0) ? double(fNFission) : 1.0;

    std::set<std::pair<int, int>> keys;
    for (const auto& kv : fPrimaryMap) keys.insert(kv.first);
    for (const auto& kv : fChainMap) keys.insert(kv.first);
    for (const auto& kv : fEndMap) keys.insert(kv.first);

    std::ofstream out("fission_yield.csv");
    out << "Z,A,primary_count,independent_yield,chain_member_count,cumulative_yield,"
           "chain_end_count,chain_end_yield\n";
    for (const auto& k : keys) {
        auto itP = fPrimaryMap.find(k);
        auto itC = fChainMap.find(k);
        auto itE = fEndMap.find(k);
        long pc = (itP != fPrimaryMap.end()) ? itP->second : 0;
        long cc = (itC != fChainMap.end()) ? itC->second : 0;
        long ec = (itE != fEndMap.end()) ? itE->second : 0;
        out << k.first << "," << k.second << "," << pc << ","
            << std::setprecision(6) << pc / norm << ","
            << cc << "," << cc / norm << ","
            << ec << "," << ec / norm << "\n";
    }
    out.close();

    // 质量链产额: β/IT 衰变保持质量数 A, 故按 A 汇总初级碎片即可
    std::map<int, long> massChain;
    for (const auto& kv : fPrimaryMap) massChain[kv.first.second] += kv.second;
    std::ofstream mout("mass_chain_yield.csv");
    mout << "A,mass_chain_count,mass_chain_yield\n";
    for (const auto& kv : massChain) {
        mout << kv.first << "," << kv.second << ","
             << std::setprecision(6) << kv.second / norm << "\n";
    }
    mout.close();

    // ---- ROOT 数据输出 (fission_yield.root): 通过 Geant4 原生 G4AnalysisManager ----
    auto* am = G4AnalysisManager::Instance();
    for (const auto& k : keys) {
        auto itP = fPrimaryMap.find(k);
        auto itC = fChainMap.find(k);
        auto itE = fEndMap.find(k);
        long pc = (itP != fPrimaryMap.end()) ? itP->second : 0;
        long cc = (itC != fChainMap.end()) ? itC->second : 0;
        long ec = (itE != fEndMap.end()) ? itE->second : 0;
        am->FillNtupleIColumn(0, 0, k.first);       // Z
        am->FillNtupleIColumn(0, 1, k.second);      // A
        am->FillNtupleDColumn(0, 2, double(pc));    // primary_count
        am->FillNtupleDColumn(0, 3, pc / norm);     // independent_yield
        am->FillNtupleDColumn(0, 4, double(cc));    // chain_member_count
        am->FillNtupleDColumn(0, 5, cc / norm);     // cumulative_yield
        am->FillNtupleDColumn(0, 6, double(ec));    // chain_end_count
        am->FillNtupleDColumn(0, 7, ec / norm);     // chain_end_yield
        am->AddNtupleRow(0);
    }

    for (const auto& kv : massChain) {
        am->FillNtupleIColumn(1, 0, kv.first);                // A
        am->FillNtupleDColumn(1, 1, double(kv.second));       // mass_chain_count
        am->FillNtupleDColumn(1, 2, kv.second / norm);        // mass_chain_yield
        am->AddNtupleRow(1);
    }

    am->FillNtupleDColumn(2, 0, double(nEvents));    // N_neutron_events
    am->FillNtupleDColumn(2, 1, double(fNFission));  // N_fission
    am->AddNtupleRow(2);

    G4cout << "N_neutron_events = " << nEvents << ", N_fission = " << fNFission
           << G4endl;
    G4cout << "Yield written to fission_yield.csv, mass_chain_yield.csv and "
              "fission_yield.root"
           << G4endl;
}

void RunAction::EndOfRunAction(const G4Run* run) {
    if (!G4Threading::IsMasterThread()) {
        // worker: 把局部统计合并进主线程
        auto* masterRM = G4MTRunManager::GetMasterRunManager();
        if (masterRM != nullptr) {
            auto* masterRA = static_cast<RunAction*>(
                const_cast<G4UserRunAction*>(masterRM->GetUserRunAction()));
            if (masterRA != nullptr) {
                G4AutoLock lock(&gMergeMutex);
                masterRA->Merge(*this);
            }
        }
        return;
    }
    // 主线程: 此时所有 worker 的 EndOfRunAction 已执行完毕
    WriteResults(run->GetNumberOfEvent());

    auto* am = G4AnalysisManager::Instance();
    am->Write();
    am->CloseFile();
}

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......
