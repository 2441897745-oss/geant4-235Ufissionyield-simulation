// fissionyield_launcher.cpp — unified launcher for the fissionyield project.
//
// This executable only resolves paths and environment variables, then
// dispatches to the locally installed Geant4 executable and Python scripts:
//   fissionyield.exe sim   [args...]  -> Geant4 fissionyield executable
//   fissionyield.exe vis   [args...]  -> Geant4 executable --vis [args...]
//   fissionyield.exe decay [args...]  -> python decay_evolution/decay_evolution.py [args...]
//   fissionyield.exe chain [args...]  -> python decay_evolution/chain_activity.py [args...]
//   fissionyield.exe env              -> show resolved paths
//
// Configuration (priority: environment > fissionyield.ini > auto-detect):
//   Environment: FISSIONYIELD_HOME, GEANT4_PREFIX, PYTHON_EXE,
//                FISSIONYIELD_GEANT4_EXE
//   INI keys:    project_dir, geant4_prefix, python_exe, geant4_exe
//   INI file:    fissionyield.ini next to the launcher or its parents.

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <string>
#include <vector>

#ifdef _WIN32
#include <process.h>
#include <windows.h>
#else
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace fs = std::filesystem;
using Path = fs::path;

namespace {

std::string trim(const std::string& s) {
    size_t b = 0;
    while (b < s.size() && std::isspace(static_cast<unsigned char>(s[b]))) ++b;
    size_t e = s.size();
    while (e > b && std::isspace(static_cast<unsigned char>(s[e - 1]))) --e;
    return s.substr(b, e - b);
}

std::string lower_ascii(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

bool starts_with(const std::string& s, const std::string& prefix) {
    return s.size() >= prefix.size() && s.compare(0, prefix.size(), prefix) == 0;
}

bool has_option(const std::vector<std::string>& args, const std::string& opt) {
    for (const auto& a : args) {
        if (a == opt || starts_with(a, opt + "=")) return true;
    }
    return false;
}

bool is_file(const Path& p) {
    std::error_code ec;
    return fs::is_regular_file(p, ec);
}

bool is_dir(const Path& p) {
    std::error_code ec;
    return fs::is_directory(p, ec);
}

Path path_from_utf8(const std::string& s) {
#ifdef _WIN32
    return fs::u8path(s);
#else
    return Path(s);
#endif
}

#ifdef _WIN32
std::wstring widen(const std::string& s) {
    if (s.empty()) return {};
    int n = MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, nullptr, 0);
    if (n <= 0) return {};
    std::wstring w(static_cast<size_t>(n - 1), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, w.data(), n);
    return w;
}

std::string narrow(const std::wstring& w) {
    if (w.empty()) return {};
    int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), -1, nullptr, 0, nullptr, nullptr);
    if (n <= 0) return {};
    std::string s(static_cast<size_t>(n - 1), '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.c_str(), -1, s.data(), n, nullptr, nullptr);
    return s;
}
#endif

std::string path_to_utf8(const Path& p) {
#ifdef _WIN32
    return narrow(p.wstring());
#else
    return p.string();
#endif
}

std::string env_get_string(const char* name) {
#ifdef _WIN32
    const std::wstring wname = widen(name);
    DWORD n = GetEnvironmentVariableW(wname.c_str(), nullptr, 0);
    if (n == 0) return {};
    std::wstring value(static_cast<size_t>(n), L'\0');
    DWORD got = GetEnvironmentVariableW(wname.c_str(), value.data(), n);
    if (got == 0) return {};
    while (value.size() > got) value.pop_back();
    return narrow(value);
#else
    const char* v = std::getenv(name);
    return (v != nullptr) ? std::string(v) : std::string();
#endif
}

void env_set_string(const char* name, const std::string& value) {
#ifdef _WIN32
    SetEnvironmentVariableW(widen(name).c_str(), widen(value).c_str());
#else
    setenv(name, value.c_str(), 1);
#endif
}

Path env_get_path(const char* name) {
    const std::string v = env_get_string(name);
    if (v.empty()) return {};
    return path_from_utf8(v);
}

Path get_exe_dir(const char* argv0) {
#ifdef _WIN32
    std::wstring buf(32768, L'\0');
    DWORD n = GetModuleFileNameW(nullptr, buf.data(), static_cast<DWORD>(buf.size()));
    if (n > 0 && n < buf.size()) {
        buf.resize(n);
        return Path(buf).parent_path();
    }
#else
    std::error_code ec;
    Path p = fs::read_symlink("/proc/self/exe", ec);
    if (!ec && !p.empty()) return p.parent_path();
#endif
    return path_from_utf8(argv0 != nullptr ? argv0 : ".").parent_path();
}

Path current_path_safe() {
    std::error_code ec;
    Path p = fs::current_path(ec);
    return ec ? Path(".") : p;
}

bool load_ini_file(const Path& fp, std::map<std::string, std::string>& out) {
    std::ifstream in(fp);
    if (!in) return false;
    std::string line;
    bool first = true;
    while (std::getline(in, line)) {
        if (first) {
            first = false;
            if (line.size() >= 3 && static_cast<unsigned char>(line[0]) == 0xEF &&
                static_cast<unsigned char>(line[1]) == 0xBB &&
                static_cast<unsigned char>(line[2]) == 0xBF) {
                line.erase(0, 3);
            }
        }
        const std::string t = trim(line);
        if (t.empty() || t[0] == '#' || t[0] == ';') continue;
        const size_t eq = t.find('=');
        if (eq == std::string::npos) continue;
        const std::string key = lower_ascii(trim(t.substr(0, eq)));
        std::string val = trim(t.substr(eq + 1));
        if (val.size() >= 2 &&
            ((val.front() == '"' && val.back() == '"') ||
             (val.front() == '\'' && val.back() == '\''))) {
            val = val.substr(1, val.size() - 2);
        }
        out[key] = val;
    }
    return true;
}

Path resolve_relative(const Path& value, const Path& base) {
    if (value.is_absolute() || value.empty()) return value;
    const Path candidate = base / value;
    std::error_code ec;
    if (fs::exists(candidate, ec)) return fs::weakly_canonical(candidate, ec);
    return candidate;
}

Path find_geant4_data_dir(const Path& prefix) {
    if (prefix.empty()) return {};
    const Path standard = prefix / "share" / "Geant4" / "data";
    if (is_dir(standard)) return standard;
    const Path share = prefix / "share";
    if (is_dir(share)) {
        std::error_code ec;
        for (const auto& entry : fs::directory_iterator(share, ec)) {
            if (!entry.is_directory(ec)) continue;
            const std::string name = lower_ascii(path_to_utf8(entry.path().filename()));
            if (!starts_with(name, "geant4")) continue;
            const Path candidate = entry.path() / "data";
            if (is_dir(candidate)) return candidate;
        }
    }
    return {};
}

Path prefix_from_data_env() {
    const char* names[] = {"G4NEUTRONHPDATA", "G4RADIOACTIVEDATA",
                           "G4ENSDFSTATEDATA", "G4EMLOWDATA"};
    for (const char* name : names) {
        const Path p = env_get_path(name);
        if (p.empty()) continue;
        Path anc = p;
        for (int i = 0; i < 10 && !anc.empty(); ++i) {
            if (!find_geant4_data_dir(anc).empty()) return anc;
            const Path parent = anc.parent_path();
            if (parent == anc) break;
            anc = parent;
        }
    }
    return {};
}

Path scan_common_geant4_prefix() {
#ifdef _WIN32
    const std::vector<Path> bases = {
        Path(L"C:\\Program Files"),
        Path(L"C:\\Program Files (x86)"),
        Path(L"C:\\"),
    };
    for (const auto& base : bases) {
        if (!is_dir(base)) continue;
        std::error_code ec;
        for (const auto& entry : fs::directory_iterator(base, ec)) {
            if (!entry.is_directory(ec)) continue;
            const Path dir = entry.path();
            if (!find_geant4_data_dir(dir).empty()) return dir;
            const std::string name = lower_ascii(path_to_utf8(dir.filename()));
            if (starts_with(name, "geant4")) {
                std::error_code ec2;
                for (const auto& sub : fs::directory_iterator(dir, ec2)) {
                    if (!sub.is_directory(ec2)) continue;
                    if (!find_geant4_data_dir(sub.path()).empty()) return sub.path();
                }
            }
        }
    }
#endif
    return {};
}

struct Config {
    Path exe_dir;
    Path project_dir;
    Path geant4_prefix;
    Path geant4_data_dir;
    std::string python_exe;
    Path geant4_exe;
    Path default_endf;
    std::map<std::string, std::string> ini;
    Path ini_dir;
};

void add_path_entry(const Path& dir) {
    if (dir.empty() || !is_dir(dir)) return;
    const std::string d = path_to_utf8(dir);
    const std::string cur = env_get_string("PATH");
#ifdef _WIN32
    const char sep = ';';
#else
    const char sep = ':';
#endif
    if (cur.empty()) {
        env_set_string("PATH", d);
    } else if (cur.find(d) == std::string::npos) {
        env_set_string("PATH", d + sep + cur);
    }
}

void add_lib_entry(const Path& dir) {
#ifndef _WIN32
    if (dir.empty() || !is_dir(dir)) return;
    const std::string d = path_to_utf8(dir);
    const std::string cur = env_get_string("LD_LIBRARY_PATH");
    if (cur.empty()) {
        env_set_string("LD_LIBRARY_PATH", d);
    } else if (cur.find(d) == std::string::npos) {
        env_set_string("LD_LIBRARY_PATH", d + ":" + cur);
    }
#else
    (void)dir;
#endif
}

Path find_data_subdir(const Path& data_dir, const std::string& prefix_name) {
    const std::string want = lower_ascii(prefix_name);
    std::vector<Path> hits;
    std::error_code ec;
    for (const auto& entry : fs::directory_iterator(data_dir, ec)) {
        if (!entry.is_directory(ec)) continue;
        const std::string name = lower_ascii(path_to_utf8(entry.path().filename()));
        if (starts_with(name, want)) hits.push_back(entry.path());
    }
    if (hits.empty()) return {};
    std::sort(hits.begin(), hits.end(),
              [](const Path& a, const Path& b) {
                  return path_to_utf8(a.filename()) < path_to_utf8(b.filename());
              });
    return hits.back();
}

void setup_geant4_environment(const Config& cfg) {
    if (!cfg.geant4_prefix.empty()) {
        add_path_entry(cfg.geant4_prefix / "bin");
        add_lib_entry(cfg.geant4_prefix / "lib");
    }
    if (!cfg.geant4_data_dir.empty()) {
        struct Mapping {
            const char* var;
            const char* subdir_prefix;
        };
        const Mapping mappings[] = {
            {"G4NEUTRONHPDATA", "G4NDL"},
            {"G4RADIOACTIVEDATA", "RadioactiveDecay"},
            {"G4LEVELGAMMADATA", "PhotonEvaporation"},
            {"G4ENSDFSTATEDATA", "G4ENSDFSTATE"},
            {"G4EMLOWDATA", "G4EMLOW"},
            {"G4LEDATA", "G4EMLOW"},
            {"G4ABLADATA", "G4ABLA"},
            {"G4INCLDATA", "G4INCL"},
            {"G4PARTICLEXSDATA", "G4PARTICLEXS"},
            {"G4SAIDXSDATA", "G4SAIDDATA"},
            {"G4PIIDATA", "G4PII"},
            {"G4REALSURFACEDATA", "RealSurface"},
            {"G4CHANNELINGDATA", "G4CHANNELING"},
            {"G4TENDLDATA", "G4TENDL"},
            {"G4URRPTDATA", "G4URRPT"},
            {"G4NUDEXLIBDATA", "G4NUDEXLIB"},
        };
        for (const auto& m : mappings) {
            if (!env_get_string(m.var).empty()) continue;
            const Path dir = find_data_subdir(cfg.geant4_data_dir, m.subdir_prefix);
            if (!dir.empty()) env_set_string(m.var, path_to_utf8(dir));
        }
    }
    if (!cfg.python_exe.empty()) {
        const Path py = path_from_utf8(cfg.python_exe);
        if (py.has_parent_path()) add_path_entry(py.parent_path());
    }
}

Config resolve_config(const char* argv0) {
    Config cfg;
    cfg.exe_dir = get_exe_dir(argv0);
    const Path cwd = current_path_safe();

    std::vector<Path> ini_candidates;
    Path dir = cfg.exe_dir;
    for (int i = 0; i < 4 && !dir.empty(); ++i) {
        ini_candidates.push_back(dir / "fissionyield.ini");
        const Path parent = dir.parent_path();
        if (parent == dir) break;
        dir = parent;
    }
    ini_candidates.push_back(cwd / "fissionyield.ini");
    for (const auto& fp : ini_candidates) {
        if (!is_file(fp)) continue;
        std::map<std::string, std::string> values;
        if (load_ini_file(fp, values)) {
            cfg.ini = values;
            cfg.ini_dir = fp.parent_path();
            break;
        }
    }

    std::string s = env_get_string("FISSIONYIELD_HOME");
    if (!s.empty()) {
        cfg.project_dir = path_from_utf8(s);
    } else if (cfg.ini.count("project_dir")) {
        cfg.project_dir = resolve_relative(
            path_from_utf8(cfg.ini["project_dir"]), cfg.ini_dir);
    }
    if (cfg.project_dir.empty() || !is_dir(cfg.project_dir)) {
        std::vector<Path> starts = {cfg.exe_dir, cfg.exe_dir.parent_path(),
                                    cfg.exe_dir.parent_path().parent_path(), cwd};
        for (const auto& start : starts) {
            if (start.empty()) continue;
            if (is_file(start / "decay_evolution" / "decay_evolution.py") ||
                is_file(start / "fissionyield.cc")) {
                cfg.project_dir = start;
                break;
            }
        }
    }
    if (cfg.project_dir.empty()) cfg.project_dir = cfg.exe_dir;
    std::error_code ec;
    if (fs::exists(cfg.project_dir, ec)) {
        cfg.project_dir = fs::weakly_canonical(cfg.project_dir, ec);
    }

    s = env_get_string("GEANT4_PREFIX");
    if (s.empty()) s = env_get_string("G4INSTALL");
    if (!s.empty()) {
        cfg.geant4_prefix = path_from_utf8(s);
    } else if (cfg.ini.count("geant4_prefix")) {
        cfg.geant4_prefix = resolve_relative(
            path_from_utf8(cfg.ini["geant4_prefix"]), cfg.ini_dir);
    }
    if (cfg.geant4_prefix.empty()) cfg.geant4_prefix = prefix_from_data_env();
    if (cfg.geant4_prefix.empty()) cfg.geant4_prefix = scan_common_geant4_prefix();
    if (!cfg.geant4_prefix.empty()) {
        cfg.geant4_data_dir = find_geant4_data_dir(cfg.geant4_prefix);
    }

    s = env_get_string("PYTHON_EXE");
    if (s.empty()) s = env_get_string("FISSIONYIELD_PYTHON");
    if (!s.empty()) {
        cfg.python_exe = s;
    } else if (cfg.ini.count("python_exe")) {
        cfg.python_exe = cfg.ini["python_exe"];
    }
    if (cfg.python_exe.empty()) {
#ifdef _WIN32
        const Path venv = cfg.project_dir / ".venv" / "Scripts" / "python.exe";
#else
        const Path venv = cfg.project_dir / ".venv" / "bin" / "python";
#endif
        if (is_file(venv)) {
            cfg.python_exe = path_to_utf8(venv);
        } else {
#ifdef _WIN32
            cfg.python_exe = "python";
#else
            cfg.python_exe = "python3";
#endif
        }
    }

    s = env_get_string("FISSIONYIELD_GEANT4_EXE");
    if (s.empty()) s = env_get_string("FISSIONYIELD_EXE");
    if (!s.empty()) {
        cfg.geant4_exe = path_from_utf8(s);
    } else if (cfg.ini.count("geant4_exe")) {
        cfg.geant4_exe = resolve_relative(
            path_from_utf8(cfg.ini["geant4_exe"]), cfg.project_dir);
    }
    if (cfg.geant4_exe.empty()) {
        const std::vector<Path> candidates = {
            cfg.project_dir / "build" / "fissionyield.exe",
            cfg.project_dir / "build" / "fissionyield",
            cfg.geant4_prefix / "bin" / "fissionyield.exe",
            cfg.geant4_prefix / "bin" / "fissionyield",
        };
        for (const auto& c : candidates) {
            if (!c.empty() && is_file(c)) {
                cfg.geant4_exe = c;
                break;
            }
        }
    }

    cfg.default_endf =
        cfg.project_dir / "data" / "endf" / "decay-version.VIII.1.tar.gz";
    return cfg;
}

int run_process(const std::string& program, const std::vector<std::string>& args) {
#ifdef _WIN32
    std::vector<std::wstring> wargs;
    wargs.reserve(args.size() + 1);
    wargs.push_back(widen(program));
    for (const auto& a : args) wargs.push_back(widen(a));
    std::vector<const wchar_t*> argv;
    argv.reserve(wargs.size() + 1);
    for (const auto& w : wargs) argv.push_back(w.c_str());
    argv.push_back(nullptr);
    const intptr_t rc = _wspawnvp(_P_WAIT, argv[0], argv.data());
    if (rc == -1) {
        std::cerr << "fissionyield: failed to start: " << program
                  << " (errno=" << errno << ")\n";
        return 127;
    }
    return static_cast<int>(rc);
#else
    std::vector<std::string> storage;
    storage.reserve(args.size() + 1);
    storage.push_back(program);
    for (const auto& a : args) storage.push_back(a);
    std::vector<char*> argv;
    argv.reserve(storage.size() + 1);
    for (auto& s : storage) argv.push_back(&s[0]);
    argv.push_back(nullptr);

    const pid_t pid = fork();
    if (pid < 0) {
        std::cerr << "fissionyield: fork failed\n";
        return 127;
    }
    if (pid == 0) {
        execvp(program.c_str(), argv.data());
        _exit(127);
    }
    int status = 0;
    if (waitpid(pid, &status, 0) < 0) return 1;
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    return 1;
#endif
}

void print_usage(std::ostream& os) {
    os << "fissionyield unified launcher\n\n"
       << "Usage:\n"
       << "  fissionyield.exe sim   [args...]  Run Geant4 simulation\n"
       << "  fissionyield.exe vis   [args...]  Run Geant4 interactive visualization (--vis)\n"
       << "  fissionyield.exe decay [args...]  Run decay_evolution.py\n"
       << "  fissionyield.exe chain [args...]  Run chain_activity.py\n"
       << "  fissionyield.exe env              Show resolved paths\n"
       << "  fissionyield.exe help             Show this help\n\n"
       << "Environment overrides:\n"
       << "  FISSIONYIELD_HOME   project root directory\n"
       << "  GEANT4_PREFIX       Geant4 installation prefix (bin/, share/Geant4/data/)\n"
       << "  PYTHON_EXE          Python executable used for decay/chain scripts\n"
       << "  FISSIONYIELD_GEANT4_EXE  path to built Geant4 fissionyield executable\n\n"
       << "Optional fissionyield.ini next to the launcher accepts keys:\n"
       << "  project_dir, geant4_prefix, python_exe, geant4_exe\n\n"
       << "Examples:\n"
       << "  fissionyield.exe sim 1000\n"
       << "  fissionyield.exe vis\n"
       << "  fissionyield.exe decay --yield-file runs\\my_run\\fission_yield.csv"
          " --cooling-time \"10 min\" --total-fissions 1e18 --out-dir runs\\my_run\n"
       << "  fissionyield.exe chain --yield-file runs\\my_run\\fission_yield.csv"
          " --chain Sr-90 --out-dir runs\\my_run\n";
}

void print_env(const Config& cfg) {
    auto line = [](const std::string& key, const Path& p) {
        std::cout << key << ": " << (p.empty() ? "(not found)" : path_to_utf8(p))
                  << (p.empty() ? "" : (fs::exists(p) ? "  [ok]" : "  [missing]"))
                  << "\n";
    };
    std::cout << "Launcher directory: " << path_to_utf8(cfg.exe_dir) << "\n";
    line("Project directory", cfg.project_dir);
    line("Geant4 prefix", cfg.geant4_prefix);
    line("Geant4 data dir", cfg.geant4_data_dir);
    line("Geant4 executable", cfg.geant4_exe);
    line("Default ENDF file", cfg.default_endf);
    std::cout << "Python executable: " << cfg.python_exe << "\n";
    std::cout << "decay_evolution.py: "
              << path_to_utf8(cfg.project_dir / "decay_evolution" / "decay_evolution.py")
              << "\n";
    std::cout << "chain_activity.py: "
              << path_to_utf8(cfg.project_dir / "decay_evolution" / "chain_activity.py")
              << "\n";
}

int run_python_script(const Config& cfg, const char* script_name,
                      const std::vector<std::string>& user_args) {
    const Path script = cfg.project_dir / "decay_evolution" / script_name;
    if (!is_file(script)) {
        std::cerr << "fissionyield: script not found: " << path_to_utf8(script) << "\n";
        return 1;
    }
    std::vector<std::string> args;
    args.push_back(path_to_utf8(script));
    if (!has_option(user_args, "--endf") && is_file(cfg.default_endf)) {
        args.push_back("--endf");
        args.push_back(path_to_utf8(cfg.default_endf));
    }
    args.insert(args.end(), user_args.begin(), user_args.end());
    return run_process(cfg.python_exe, args);
}

}  // namespace

int main(int argc, char** argv) {
#ifdef _WIN32
    SetConsoleOutputCP(CP_UTF8);
#endif
    const Config cfg = resolve_config(argc > 0 ? argv[0] : ".");

    if (argc < 2) {
        print_usage(std::cout);
        return 0;
    }
    const std::string cmd = lower_ascii(argv[1]);
    std::vector<std::string> args;
    for (int i = 2; i < argc; ++i) args.emplace_back(argv[i]);

    if (cmd == "help" || cmd == "-h" || cmd == "--help" || cmd == "?") {
        print_usage(std::cout);
        return 0;
    }
    if (cmd == "env") {
        print_env(cfg);
        return 0;
    }

    setup_geant4_environment(cfg);

    if (cmd == "sim" || cmd == "run") {
        if (cfg.geant4_exe.empty() || !is_file(cfg.geant4_exe)) {
            std::cerr << "fissionyield: Geant4 executable not found. "
                         "Build the project first or set FISSIONYIELD_GEANT4_EXE / "
                         "geant4_exe in fissionyield.ini.\n";
            return 1;
        }
        return run_process(path_to_utf8(cfg.geant4_exe), args);
    }
    if (cmd == "vis" || cmd == "visualize") {
        if (cfg.geant4_exe.empty() || !is_file(cfg.geant4_exe)) {
            std::cerr << "fissionyield: Geant4 executable not found. "
                         "Build the project first or set FISSIONYIELD_GEANT4_EXE / "
                         "geant4_exe in fissionyield.ini.\n";
            return 1;
        }
        std::vector<std::string> vis_args;
        vis_args.push_back("--vis");
        vis_args.insert(vis_args.end(), args.begin(), args.end());
        return run_process(path_to_utf8(cfg.geant4_exe), vis_args);
    }
    if (cmd == "decay" || cmd == "evolution") {
        return run_python_script(cfg, "decay_evolution.py", args);
    }
    if (cmd == "chain" || cmd == "activity") {
        return run_python_script(cfg, "chain_activity.py", args);
    }

    std::cerr << "fissionyield: unknown command '" << argv[1] << "'\n\n";
    print_usage(std::cerr);
    return 2;
}
