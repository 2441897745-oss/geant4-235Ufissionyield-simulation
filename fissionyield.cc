//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#include "G4RunManagerFactory.hh"
#include "G4UImanager.hh"
#include "G4UIExecutive.hh"
#include "G4VisExecutive.hh"
#include "G4ParticleHPManager.hh"
#include "DetectorConstruction.hh"
#include "FTFP_BERT_HP.hh"
#include "ActionInitialization.hh"
#include <fstream>
#include <string>

int main(int argc, char** argv) {
    auto* runManager = G4RunManagerFactory::CreateRunManager();

    G4ParticleHPManager::GetInstance()->SetProduceFissionFragments(true);

    runManager->SetUserInitialization(new DetectorConstruction());
    runManager->SetUserInitialization(new FTFP_BERT_HP(0));
    runManager->SetUserInitialization(new ActionInitialization());

    G4UImanager* ui = G4UImanager::GetUIpointer();

    // 用法:
    //   ./fissionyield                 默认跑 100000 个中子(批处理)
    //   ./fissionyield 1               只跑 1 个中子(批处理)
    //   ./fissionyield run.mac         执行宏文件(粒子数由宏里的 /run/beamOn 决定)
    //   ./fissionyield --vis           启动交互式可视化(自动查找 init_vis.mac)
    //   ./fissionyield --vis vis.mac   执行指定可视化宏后进入交互式界面
    long nEvents = 100000;
    std::string macro;
    bool visMode = false;
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--vis" || arg == "-v" || arg == "--visualize") {
            visMode = true;
        } else if (arg.size() > 4 && arg.compare(arg.size() - 4, 4, ".mac") == 0) {
            macro = arg;
        } else {
            nEvents = std::stol(arg);
        }
    }

    G4VisManager* visManager = nullptr;
    G4UIExecutive* session = nullptr;
    if (visMode) {
        visManager = new G4VisExecutive();
        visManager->Initialize();
        int uiArgc = 1;
        char* uiArgv[] = {argv[0], nullptr};
        session = new G4UIExecutive(uiArgc, uiArgv);
    }

    ui->ApplyCommand("/run/initialize");

    if (visMode) {
        std::string visMacro = macro;
        if (visMacro.empty()) {
            const char* candidates[] = {
                "init_vis.mac", "../init_vis.mac", "../../init_vis.mac"
            };
            for (const char* candidate : candidates) {
                std::ifstream test(candidate);
                if (test.good()) {
                    visMacro = candidate;
                    break;
                }
            }
            if (visMacro.empty()) visMacro = "init_vis.mac";
        }
        ui->ApplyCommand("/control/execute " + visMacro);
        session->SessionStart();
        delete session;
        delete visManager;
    } else if (!macro.empty()) {
        ui->ApplyCommand("/control/execute " + macro);
    } else {
        ui->ApplyCommand("/run/beamOn " + std::to_string(nEvents));
    }

    delete runManager;
    return 0;
}

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......