// Runs the real firmware on a Mac, without a display. Build: sh sim/build.sh
//
// Usage: sim/build/sim <link for the serial port> <folder that acts as flash>
// The Mac program then uses NODDECK_PORT=<link>. Typing the test commands of the firmware works too,
// plus "SHOT <file>" (raw RGB565, 480 x 480), "FINGER <x> <y>", "FINGER UP" and "QUIT".
#include <fcntl.h>
#include <termios.h>
#include <unistd.h>

#include "../src/main.cpp"

SerialSim Serial;
WireSim Wire;
FlashSim LittleFS;
EspSim ESP;

static void shot(const char *path) {
  lv_refr_now(nullptr);
  lv_draw_buf_t *b = lv_draw_buf_create(BREITE, HOEHE, LV_COLOR_FORMAT_RGB565, BREITE * 2);
  if (lv_snapshot_take_to_draw_buf(lv_screen_active(), LV_COLOR_FORMAT_RGB565, b) == LV_RESULT_OK) {
    if (FILE *f = fopen(path, "wb")) {
      fwrite(b->data, 1, BREITE * HOEHE * 2, f);
      fclose(f);
    }
  }
  lv_draw_buf_destroy(b);
  printf("SHOT %s\n", path);
}

int main(int argc, char **argv) {
  if (argc != 3) return fprintf(stderr, "Usage: sim <port link> <flash folder>\n"), 2;
  setvbuf(stdout, nullptr, _IOLBF, 0);
  const int fd = posix_openpt(O_RDWR | O_NOCTTY);
  if (fd < 0 || grantpt(fd) || unlockpt(fd)) return perror("pty"), 1;
  const int keep = open(ptsname(fd), O_RDWR | O_NOCTTY);  // stays open, so the port survives a reconnect
  termios raw;
  tcgetattr(keep, &raw);
  cfmakeraw(&raw);
  tcsetattr(keep, TCSANOW, &raw);
  unlink(argv[1]);
  if (symlink(ptsname(fd), argv[1])) return perror("symlink"), 1;
  fcntl(fd, F_SETFL, O_NONBLOCK);
  fcntl(0, F_SETFL, O_NONBLOCK);
  Serial.fd = fd;
  LittleFS.root = argv[2];

  setup();
  char line[1600];
  size_t used = 0;
  for (;;) {
    loop();
    char c;
    while (read(0, &c, 1) == 1) {
      if (c != '\n' && used < sizeof(line) - 1) {
        line[used++] = c;
        continue;
      }
      line[used] = 0;
      used = 0;
      if (strcmp(line, "QUIT") == 0) return unlink(argv[1]), 0;
      if (strncmp(line, "SHOT ", 5) == 0) shot(line + 5);
      else if (strcmp(line, "FINGER UP") == 0) Wire.down = false;
      else if (sscanf(line, "FINGER %d %d", &Wire.x, &Wire.y) == 2) Wire.down = true;
      else if (line[0]) zeileVerarbeiten(line);
    }
  }
}
