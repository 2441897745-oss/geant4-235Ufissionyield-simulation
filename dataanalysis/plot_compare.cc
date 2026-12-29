// plot_compare.cc
// 叠加对比两个 fission_yield.root 的产额曲线(如不同模拟条件或统计量).
// 绘图风格与 plot_yield.cc 一致, 不改动原脚本; 两者可分别运行.
//
// 用法:
//   root -l -b -q '../dataanalysis/plot_compare.cc("run_a/fission_yield.root","Run A","run_b/fission_yield.root","Run B")'
//   root -l -b -q '../dataanalysis/plot_compare.cc("run_a/fission_yield.root","Run A","run_b/fission_yield.root","Run B",".")'
//   (路径含 ^ / 空格等特殊字符时, 外层用单引号包住整个参数串)
//   label1 / label2 / outDir 可省略: 标签默认取输入路径, 输出目录默认为当前目录.
//
// 输出: mass_chain_yield_compare.png / element_yield_compare.png / cumulative_yield_peakA_compare.png

#include "TFile.h"
#include "TTree.h"
#include "TH1D.h"
#include "TCanvas.h"
#include "TLegend.h"
#include "TROOT.h"
#include "TMath.h"
#include "TString.h"
#include <iostream>
#include <string>

void plot_compare(const char* rootFile1 = "",
                  const char* label1 = "",
                  const char* rootFile2 = "",
                  const char* label2 = "",
                  const char* outDir = ".")
{
    gROOT->SetBatch(kTRUE);

    if (rootFile1 == nullptr || rootFile1[0] == '\0' ||
        rootFile2 == nullptr || rootFile2[0] == '\0') {
        std::cerr << "plot_compare: two input ROOT files are required.\n"
                  << "Usage:\n"
                  << "  root -l -b -q 'plot_compare.cc("
                     "\"run_a/fission_yield.root\", \"Run A\", "
                     "\"run_b/fission_yield.root\", \"Run B\", \".\")'\n"
                  << "  labels and outDir are optional; outDir defaults to \".\".\n";
        return;
    }
    if (outDir == nullptr || outDir[0] == '\0') outDir = ".";

    auto deriveLabel = [](const char* path) -> TString {
        std::string p(path ? path : "");
        while (!p.empty() && p.back() == '/') p.pop_back();
        const size_t slash = p.find_last_of('/');
        const std::string base = (slash == std::string::npos) ? p : p.substr(slash + 1);
        if (base == "fission_yield.root" && slash != std::string::npos) {
            const std::string dir = p.substr(0, slash);
            const size_t slash2 = dir.find_last_of('/');
            const std::string parent = (slash2 == std::string::npos) ? dir : dir.substr(slash2 + 1);
            if (!parent.empty() && parent != "." && parent != "..") {
                return TString(parent.c_str());
            }
        }
        return TString(base.c_str());
    };

    const char* files[2] = {rootFile1, rootFile2};
    TString labels[2] = {
        (label1 != nullptr && label1[0] != '\0') ? TString(label1) : deriveLabel(rootFile1),
        (label2 != nullptr && label2[0] != '\0') ? TString(label2) : deriveLabel(rootFile2)
    };
    const int nSpec = 2;

    // ---- 读两个文件, 统一分箱填直方图 ----
    TH1D* hMass[nSpec];     // 质量链产额 vs A
    TH1D* hZ   [nSpec];     // 元素(独立)产额 vs Z
    TH1D* hCharge[nSpec];   // 各自最高产额质量链的累积产额 vs Z
    int   peakA [nSpec] = {0, 0};

    for (int s = 0; s < nSpec; ++s) {
        TFile* f = TFile::Open(files[s], "READ");
        if (f == nullptr || f->IsZombie()) {
            std::cerr << "plot_compare: cannot open " << files[s] << std::endl;
            return;
        }
        TTree* tNu   = (TTree*)f->Get("nuclides");
        TTree* tMass = (TTree*)f->Get("mass_chain");
        if (tNu == nullptr || tMass == nullptr) {
            std::cerr << "plot_compare: missing TTree in " << files[s] << std::endl;
            f->Close();
            return;
        }
        gROOT->cd();  // 直方图放内存, 不写回只读文件

        hMass[s] = new TH1D(Form("h_mass_chain_yield_s%d", s + 1),
                            "Mass chain yield comparison", 111, 59.5, 170.5);
        hZ[s]    = new TH1D(Form("h_element_yield_s%d",   s + 1),
                            "Independent yield comparison", 101, -0.5, 100.5);

        int A = 0;
        double mCount = 0., mYield = 0.;
        tMass->SetBranchAddress("A", &A);
        tMass->SetBranchAddress("mass_chain_count", &mCount);
        tMass->SetBranchAddress("mass_chain_yield", &mYield);
        int pA = 0; double peakCount = -1.;
        for (Long64_t i = 0; i < tMass->GetEntries(); ++i) {
            tMass->GetEntry(i);
            hMass[s]->Fill(A, mYield);
            if (mCount > peakCount) { peakCount = mCount; pA = A; }
        }

        // 该文件的最高产额质量链(用于累积产额曲线)
        hCharge[s] = new TH1D(Form("h_charge_s%d_A%d", s + 1, pA),
                              Form("Cumulative yield for A=%d", pA),
                              101, -0.5, 100.5);
        peakA[s] = pA;

        int Z = 0, nA = 0;
        double indY = 0., cumY = 0.;
        tNu->SetBranchAddress("Z", &Z);
        tNu->SetBranchAddress("A", &nA);
        tNu->SetBranchAddress("independent_yield", &indY);
        tNu->SetBranchAddress("cumulative_yield", &cumY);
        for (Long64_t i = 0; i < tNu->GetEntries(); ++i) {
            tNu->GetEntry(i);
            hZ[s]->Fill(Z, indY);
            if (nA == peakA[s]) hCharge[s]->Fill(Z, cumY);
        }

        f->Close();
    }

    // ---- 叠加画图并保存 ----
    int lineColors[2] = {kBlue + 1, kRed + 2};

    for (int s = 0; s < nSpec; ++s) {
        hMass[s]->SetStats(0);
        hMass[s]->SetLineWidth(2);
        hMass[s]->SetLineColor(lineColors[s]);
        hZ[s]->SetStats(0);
        hZ[s]->SetLineWidth(2);
        hZ[s]->SetLineColor(lineColors[s]);
        hCharge[s]->SetStats(0);
        hCharge[s]->SetLineWidth(2);
        hCharge[s]->SetLineColor(lineColors[s]);
    }

    // y 轴上限留出余量: 把两条曲线的最高点压到纵轴约2/3以内, 给图例留空间
    double maxVal[3] = {0., 0., 0.};
    for (int s = 0; s < nSpec; ++s) {
        maxVal[0] = TMath::Max(maxVal[0], hMass[s]->GetMaximum());
        maxVal[1] = TMath::Max(maxVal[1], hZ[s]->GetMaximum());
        maxVal[2] = TMath::Max(maxVal[2], hCharge[s]->GetMaximum());
    }

    auto makeLegend = []() {
        TLegend* leg = new TLegend(0.18, 0.72, 0.95, 0.94);  // 顶部留空区, 图例不压曲线
        leg->SetTextSize(0.028);
        leg->SetBorderSize(0);
        leg->SetFillStyle(0);
        return leg;
    };

    // 1) 质量链产额 vs A
    TCanvas cMass("cMass", "Mass chain yield comparison", 900, 600);
    cMass.SetGrid();
    hMass[0]->SetTitle("Mass chain yield comparison;A;yield per fission");
    hMass[0]->SetMaximum(maxVal[0] * 1.5);
    hMass[0]->Draw("HIST");
    for (int s = 1; s < nSpec; ++s) {
        hMass[s]->Draw("HIST SAME");
    }
    TLegend* legMass = makeLegend();
    legMass->AddEntry(hMass[0], Form("%s", labels[0].Data(), peakA[0]), "l");
    for (int s = 1; s < nSpec; ++s)
        legMass->AddEntry(hMass[s], Form("%s", labels[s].Data(), peakA[s]), "l");
    legMass->Draw();
    cMass.SaveAs(Form("%s/mass_chain_yield_compare.png", outDir));

    // 2) 元素(独立)产额 vs Z
    TCanvas cZ("cZ", "Element yield comparison", 900, 600);
    cZ.SetGrid();
    hZ[0]->SetTitle("Independent yield comparison;Z;yield per fission");
    hZ[0]->SetMaximum(maxVal[1] * 1.5);
    hZ[0]->Draw("HIST");
    for (int s = 1; s < nSpec; ++s) {
        hZ[s]->Draw("HIST SAME");
    }
    TLegend* legZ = makeLegend();
    for (int s = 0; s < nSpec; ++s) legZ->AddEntry(hZ[s], labels[s].Data(), "l");
    legZ->Draw();
    cZ.SaveAs(Form("%s/element_yield_compare.png", outDir));

    // 3) 各自最高产额质量链的累积产额 vs Z (峰值 A 按文件分别取)
    TCanvas cCharge("cCharge", "Cumulative yield comparison", 900, 600);
    cCharge.SetGrid();
    hCharge[0]->SetTitle(Form("Cumulative yield comparison;Z;yield per fission"));
    hCharge[0]->SetMaximum(maxVal[2] * 1.5);
    hCharge[0]->Draw("HIST");
    for (int s = 1; s < nSpec; ++s) {
        hCharge[s]->Draw("HIST SAME");
    }
    TLegend* legCharge = makeLegend();
    for (int s = 0; s < nSpec; ++s)
        legCharge->AddEntry(hCharge[s], Form("%s (A=%d)", labels[s].Data(), peakA[s]), "l");
    legCharge->Draw();
    cCharge.SaveAs(Form("%s/cumulative_yield_peakA_compare.png", outDir));

    std::cout << "plot_compare: wrote mass_chain_yield_compare.png, element_yield_compare.png, "
                 "cumulative_yield_peakA_compare.png (peak A = " << peakA[0]
              << ", " << peakA[1] << ")" << std::endl;
}