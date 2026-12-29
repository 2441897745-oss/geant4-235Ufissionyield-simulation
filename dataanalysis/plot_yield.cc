// plot_yield.cc
// 读取 fission_yield.root 并绘图(与仿真主程序解耦, 调整图表只改这个脚本).
//
// 用法:
//   root -l -b -q ./plot_yield.cc
//   root -l -b -q './plot_yield.cc("fission_yield.root")'
//   root -l -b -q './plot_yield.cc("fission_yield.root", ".")'
//
// 输出: mass_chain_yield.png / element_yield.png / cumulative_yield_peakA.png

#include "TFile.h"
#include "TTree.h"
#include "TH1D.h"
#include "TCanvas.h"
#include "TROOT.h"
#include "TString.h"
#include <iostream>

void plot_yield(const char* rootFile = "fission_yield.root",
                const char* outDir = ".")
{
    gROOT->SetBatch(kTRUE);

    TFile* f = TFile::Open(rootFile, "READ");
    if (f == nullptr || f->IsZombie()) {
        std::cerr << "plot_yield: cannot open " << rootFile << std::endl;
        return;
    }
    TTree* tNu = (TTree*)f->Get("nuclides");
    TTree* tMass = (TTree*)f->Get("mass_chain");
    if (tNu == nullptr || tMass == nullptr) {
        std::cerr << "plot_yield: missing TTree in " << rootFile << std::endl;
        f->Close();
        return;
    }
    gROOT->cd();  // 后续新建的直方图放在内存, 不写回只读文件

    // ---- 1) 质量链产额 vs A ----
    TH1D* hMass = new TH1D("h_mass_chain_yield",
                           "Mass chain yield;A;yield per fission", 111, 59.5, 170.5);
    int A = 0;
    double mCount = 0.;
    double mYield = 0.; 
    tMass->SetBranchAddress("A", &A);
    tMass->SetBranchAddress("mass_chain_count", &mCount);
    tMass->SetBranchAddress("mass_chain_yield", &mYield);
    int peakA = 0;
    double peakCount = -1.;
    for (Long64_t i = 0; i < tMass->GetEntries(); ++i) {
        tMass->GetEntry(i);
        hMass->Fill(A, mYield);
        if (mCount > peakCount) {
            peakCount = mCount;
            peakA = A;
        }
    }

    // ---- 2) 元素(独立)产额 vs Z, 3) 最高产额质量链的累积产额 vs Z ----
    TH1D* hZ = new TH1D("h_element_yield",
                        "Independent yield vs Z;Z;yield per fission", 101, -0.5, 100.5);
    TH1D* hCharge = new TH1D(Form("h_charge_A%d", peakA),
                             Form("Cumulative yield for A=%d;Z;yield per fission", peakA),
                             101, -0.5, 100.5);
    int Z = 0, nA = 0;
    double indY = 0., cumY = 0.;
    tNu->SetBranchAddress("Z", &Z);
    tNu->SetBranchAddress("A", &nA);
    tNu->SetBranchAddress("independent_yield", &indY);
    tNu->SetBranchAddress("cumulative_yield", &cumY);
    for (Long64_t i = 0; i < tNu->GetEntries(); ++i) {
        tNu->GetEntry(i);
        hZ->Fill(Z, indY);
        if (nA == peakA) hCharge->Fill(Z, cumY);
    }

    // ---- 画图并保存 (在这里随意改颜色/线宽/标题/范围/输出格式) ----
    hMass->SetStats(0);
    hMass->SetLineWidth(2);
    hMass->SetLineColor(kBlue + 1);
    TCanvas cMass("cMass", "Mass chain yield", 900, 600);
    cMass.SetGrid();
    hMass->Draw("HIST");
    cMass.SaveAs(Form("%s/mass_chain_yield.png", outDir));

    hZ->SetStats(0);
    hZ->SetLineWidth(2);
    hZ->SetLineColor(kRed + 1);
    TCanvas cZ("cZ", "Element yield", 900, 600);
    cZ.SetGrid();
    hZ->Draw("HIST");
    cZ.SaveAs(Form("%s/element_yield.png", outDir));

    hCharge->SetStats(0);
    hCharge->SetLineWidth(2);
    hCharge->SetLineColor(kGreen + 2);
    TCanvas cCharge("cCharge", "Cumulative yield of peak mass chain", 900, 600);
    cCharge.SetGrid();
    hCharge->Draw("HIST");
    cCharge.SaveAs(Form("%s/cumulative_yield_peakA.png", outDir));

    std::cout << "plot_yield: wrote mass_chain_yield.png, element_yield.png, "
                 "cumulative_yield_peakA.png (peak A = "
              << peakA << ")" << std::endl;

    f->Close();
}
