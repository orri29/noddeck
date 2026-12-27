#pragma once
#include <dirent.h>

#include <memory>

#include "Arduino.h"
struct File {   // like on the ESP32, a File is a handle that can be copied
  std::shared_ptr<FILE> f;
  std::shared_ptr<DIR> d;
  std::string path, base;
  explicit operator bool() const { return f || d; }
  const char *name() const { return base.c_str(); }
  size_t size() { struct stat s; return stat(path.c_str(), &s) ? 0 : s.st_size; }
  size_t read(uint8_t *b, size_t n) { return fread(b, 1, n, f.get()); }
  size_t write(const uint8_t *b, size_t n) { return fwrite(b, 1, n, f.get()); }
  void close() { f.reset(); d.reset(); }
  File openNextFile() {
    while (dirent *e = d ? readdir(d.get()) : nullptr) {
      if (e->d_name[0] == '.') continue;
      File n;
      n.base = e->d_name;
      n.path = path + "/" + n.base;
      n.f.reset(fopen(n.path.c_str(), "rb"), [](FILE *x) { if (x) fclose(x); });
      return n;
    }
    return {};
  }
};
struct FlashSim {
  std::string root;
  bool begin(bool) { return true; }
  bool exists(const char *p) { return access((root + p).c_str(), F_OK) == 0; }
  bool remove(const char *p) { return unlink((root + p).c_str()) == 0; }
  File open(const char *p, const char *mode = "r", bool create = false) {
    File n;
    n.path = root + p;
    struct stat s;
    if (create) mkdir(n.path.substr(0, n.path.rfind('/')).c_str(), 0755);
    if (!stat(n.path.c_str(), &s) && S_ISDIR(s.st_mode)) {
      n.d.reset(opendir(n.path.c_str()), [](DIR *x) { if (x) closedir(x); });
    } else if (FILE *x = fopen(n.path.c_str(), mode)) {
      n.f.reset(x, fclose);
    }
    return n;
  }
};
extern FlashSim LittleFS;
