//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......

#ifndef FissionLog_h
#define FissionLog_h 1

#include "G4Types.hh"
#include <cstdlib>

// 由环境变量控制裂变物理过程的详细日志:
//   FISSION_LOG=1            开启 (默认只记录前 FISSION_LOG_MAX_EVENTS 个事件)
//   FISSION_LOG_MAX_EVENTS=N 只记录 eventID < N (默认 10; 设为负数表示不限)
//   FISSION_LOG_EVENT=K      只记录 eventID == K 这一个事件(优先级最高)
namespace FissionLog
{
struct Config
{
  bool enabled = false;
  int onlyEvent = -1;
  int maxEvents = 10;
};

inline const Config& Get()
{
  static const Config cfg = []() {
    Config c;
    const char* e = std::getenv("FISSION_LOG");
    c.enabled = (e != nullptr && e[0] != '\0' && e[0] != '0');
    const char* only = std::getenv("FISSION_LOG_EVENT");
    if (only != nullptr && only[0] != '\0') c.onlyEvent = std::atoi(only);
    const char* maxe = std::getenv("FISSION_LOG_MAX_EVENTS");
    if (maxe != nullptr && maxe[0] != '\0') c.maxEvents = std::atoi(maxe);
    return c;
  }();
  return cfg;
}

inline bool Enabled(G4int eventID)
{
  const Config& c = Get();
  if (!c.enabled) return false;
  if (c.onlyEvent >= 0) return eventID == c.onlyEvent;
  if (c.maxEvents < 0) return true;
  return eventID < c.maxEvents;
}
}  // namespace FissionLog

#endif

//....oooOO0OOooo........oooOO0OOooo........oooOO0OOooo........oooOO0OOooo......
