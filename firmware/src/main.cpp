// NodDeck: every Claude Code session is a key, next to them pages with your own keys for your Mac.
//
// The display does not know what a key means. It only reports what was tapped. What happens then is
// decided and checked on the Mac (mac/noddeck/link.py).
//
// Lines from the display:  DECK READY | PONG NODDECK 1 KEYS <checksum> PAGE <n> | KEY <1-18> | JUMP <session>
//                          ANSWER <session> <number> <digit> | RESEND | ICON? <icon> | INFO ...
//                          SHOWN <checksum> = this list has been drawn (for measuring)
//                          DONE KEYS | DONE <icon> = stored after KEND or IEND. While the display writes to its
//                          flash it can miss what arrives, so the Mac waits for this line before it goes on.
//                          The checksum in PONG covers all K lines, if it is wrong the Mac sends them again.
// Lines from the Mac:      PING | OK <n> | FAIL <n> | JOK <session> | JFAIL <session>
//                          AOK <number> | AFAIL <number> | TIME <clock>|<day>|<date>
//                          LIMIT, then up to two times "\t<percent>|<label>"
//                          LIST, per session "S <session> <F|W|L|G|R><color 0-9>\t<time>\t<name>", with an open question
//                          "Q <session> <number> <e|f|m>\t<title>\t<text>\t<hint>" and per answer
//                          "A <digit>\t<text>", finally END <checksum>. Character 30 = line break in the text.
//                          PART <checksum of the last list> instead of LIST: only changed sessions, in between
//                          "= <from>-<to>" for unchanged places of the last list. END covers the whole list.
//                          Your keys: "K <1-18> <icon or ->\t<name>" (no name = empty), finally KEND <pages>.
//                          Nine keys are one page.
//                          Icons: "I <icon> <offset> <base64>", finally IEND <icon>. The name is the FNV-1a hash.
// For testing:             TAP <n>, SESSION <n>, CHOICE <n>, PAGE <1 = sessions, 2 and up = your keys>, GROUP <n>, LIGHT <0|1>, PHOTO, GLASS, INFO

#include <Arduino.h>
#include <Arduino_GFX_Library.h>
#include <LittleFS.h>
#include <Wire.h>
#include <esp_heap_caps.h>
#include <lvgl.h>
#include <mbedtls/base64.h>

#define BREITE 480
#define HOEHE 480
#define LICHT_PIN 38
#define TOUCH_SDA 19
#define TOUCH_SCL 45
#define ANZAHL 9
#define MAX_SITZUNGEN 27
#define MAX_FRAGEN 6

#define ANTWORT_FRIST_MS 18000   // laenger als die laengste Aktion auf dem Mac (15 s)
#define VERBUNDEN_FRIST_MS 7000  // der Mac meldet sich alle 2 Sekunden

// ---- Bildschirm (Werte aus dem GFX-Beispiel fuer genau diese Platine)

static Arduino_DataBus *bus = new Arduino_SWSPI(GFX_NOT_DEFINED, 39, 48, 47, GFX_NOT_DEFINED);
static Arduino_ESP32RGBPanel *panel = new Arduino_ESP32RGBPanel(
    18, 17, 16, 21,
    11, 12, 13, 14, 0,
    8, 20, 3, 46, 9, 10,
    4, 5, 6, 7, 15,
    1, 10, 8, 50,
    1, 10, 8, 20,
    0, 12000000, false, 0, 0,
    BREITE * 10 /* Zwischenpuffer, sonst kann das Bild verrutschen */);
static Arduino_RGB_Display *gfx = new Arduino_RGB_Display(
    BREITE, HOEHE, panel, 0, true, bus, GFX_NOT_DEFINED,
    st7701_type9_init_operations, sizeof(st7701_type9_init_operations));

// ---- Drehung
// Das Geraet steht um 90 Grad im Uhrzeigersinn gedreht, damit die USB-Buchse (in der Werkslage
// rechts) nach unten zeigt. Der Bildchip dreht nicht selbst, darum wird beim Kopieren gedreht:
//   Bildpunkt (x, y) der Oberflaeche liegt auf dem Glas in Zeile HOEHE - 1 - x, Spalte y.
// Bild (glasZeile), Finger (lvglTouch) und Blaettern gehoeren zusammen: immer alle drei aendern.
static_assert(BREITE == HOEHE, "Drehung geht nur bei quadratischem Bild");

static inline uint16_t *glasZeile(uint16_t *glas, int x) { return glas + (HOEHE - 1 - x) * BREITE; }

static uint32_t kopierZeit = 0;  // Mikrosekunden, fuer INFO

static void lvglFlush(lv_display_t *d, const lv_area_t *a, uint8_t *pixel) {
  const uint32_t start = micros();
  uint16_t *glas = gfx->getFramebuffer();
  const int b = lv_area_get_width(a), h = lv_area_get_height(a);
  // Ziel Zeile fuer Zeile fuellen: der Bildspeicher ist langsam, wenn man darin springt.
  for (int x = 0; glas && x < b; x++) {
    uint16_t *z = glasZeile(glas, a->x1 + x) + a->y1;
    const uint16_t *q = (const uint16_t *)pixel + x;
    for (int y = 0; y < h; y++, q += b) z[y] = *q;
  }
  kopierZeit += micros() - start;
  lv_display_flush_ready(d);
}

// ---- Licht: ausgeschaltet laeuft alles weiter, nur dunkel. Der naechste Finger macht wieder hell.

static bool dunkel = true;  // bis zum Ende von setup()
static uint32_t lichtSeit = 0;

static void lichtSetzen(bool an) {
  dunkel = !an;
  lichtSeit = millis();
  digitalWrite(LICHT_PIN, an ? HIGH : LOW);
}

// ---- Touch (GT911)

static uint8_t touchAdresse = 0;
static uint32_t beruehrungen = 0;
static int16_t letztesX = 0, letztesY = 0;

static bool touchSchreibe(uint16_t reg, uint8_t wert) {
  Wire.beginTransmission(touchAdresse);
  Wire.write(reg >> 8);
  Wire.write(reg & 0xFF);
  Wire.write(wert);
  return Wire.endTransmission() == 0;
}

static bool touchLese(uint16_t reg, uint8_t *ziel, uint8_t anzahl) {
  Wire.beginTransmission(touchAdresse);
  Wire.write(reg >> 8);
  Wire.write(reg & 0xFF);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(touchAdresse, anzahl) != anzahl) return false;
  for (uint8_t i = 0; i < anzahl; i++) ziel[i] = Wire.read();
  return true;
}

static void touchSuchen() {
  const uint8_t moeglich[] = {0x5D, 0x14};
  for (uint8_t adresse : moeglich) {
    Wire.beginTransmission(adresse);
    if (Wire.endTransmission() == 0) {
      touchAdresse = adresse;
      return;
    }
  }
}

static void touchPflegen() {
  static uint32_t letzteSuche = 0;
  if (touchAdresse || millis() - letzteSuche < 2000) return;
  letzteSuche = millis();
  touchSuchen();
}

static void lvglTouch(lv_indev_t *, lv_indev_data_t *data) {
  static bool gedrueckt = false;
  static uint32_t letzteMeldung = 0;
  uint8_t status = 0;
  // Bit 7 = es gibt neue Daten. Ohne neue Daten gilt der letzte Zustand weiter.
  if (touchAdresse && touchLese(0x814E, &status, 1) && (status & 0x80)) {
    uint8_t p[4];
    bool finger = (status & 0x0F) > 0 && touchLese(0x8150, p, 4);
    if (finger) {
      // Der Finger wird auf dem Glas gemessen, die Oberflaeche ist gedreht (siehe Drehung).
      letztesX = HOEHE - 1 - constrain(p[2] | (p[3] << 8), 0, HOEHE - 1);
      letztesY = constrain(p[0] | (p[1] << 8), 0, BREITE - 1);
      if (!gedrueckt) beruehrungen++;
    }
    gedrueckt = finger;
    letzteMeldung = millis();
    touchSchreibe(0x814E, 0);
  } else if (gedrueckt && millis() - letzteMeldung > 300) {
    gedrueckt = false;  // Loslassen verpasst: nicht haengen bleiben
  }
  // Der Finger, der das Licht anmacht, darf nichts ausloesen: bis er weg ist, zaehlt er nicht.
  // Erst nach 150 ms ohne Finger gilt er als weg, ein kurzer Aussetzer beim Messen zaehlt nicht.
  static bool nurWecken = false;
  static uint32_t zuletztFinger = 0;
  if (gedrueckt) zuletztFinger = millis();
  else if (millis() - zuletztFinger > 150) nurWecken = false;
  if (gedrueckt && dunkel && millis() - lichtSeit > 500) {
    nurWecken = true;
    lichtSetzen(true);
  }
  data->point.x = letztesX;
  data->point.y = letztesY;
  data->state = gedrueckt && !nurWecken && !dunkel ? LV_INDEV_STATE_PRESSED : LV_INDEV_STATE_RELEASED;
}

// ---- Oberflaeche

extern "C" const lv_font_t schrift_klein;   // 18
extern "C" const lv_font_t schrift_mittel;  // 22, halbfett
extern "C" const lv_font_t schrift_gross;   // 30, halbfett

#define SCHWARZ 0x050609
#define FLAECHE 0x14161D
#define RAND 0x2A2D37
#define HELL 0xF5F6FA      // Schrift
#define NEBEN 0x969CAC     // Nebentext
#define GELB 0xFFB840      // wartet auf dich
#define ROT 0xFF5C56       // Frage, Fehler
#define BLAU 0x5C8CFF      // arbeitet
#define GRUEN 0x46CD82     // fertig, hat geklappt

// Eigene Farbe je aktiver Sitzung, vergeben von link.py (1 bis 9, 0 = keine). Dunkel genug fuer weisse Schrift.
#define ANZAHL_FARBEN 9
static const uint32_t SESSION_COLORS[ANZAHL_FARBEN] = {
    0x1F4FD8,  // Blau
    0xA81C2C,  // Rot
    0x1B7A3A,  // Gruen
    0x7A34C9,  // Lila
    0xC2570C,  // Orange
    0x0A8290,  // Tuerkis
    0xC72C82,  // Pink
    0x7A6A08,  // Senf
    0x6E4630,  // Braun
};

enum Zustand { RUHE, WARTET, GUT, SCHLECHT };
enum Seite { SITZUNGEN = 1, TASTEN = 2, FRAGE = 3 };

struct Kachel {
  lv_obj_t *feld;
  Zustand zustand;
  uint32_t seit;
  lv_obj_t *anzeige, *name;
};

static Kachel kacheln[ANZAHL];
static lv_obj_t *hinweis;
static lv_obj_t *seiten[4];  // ab 1, siehe Seite
static int offeneSeite = SITZUNGEN;
static lv_obj_t *marke;  // so viele Sitzungen brauchen dich
static lv_obj_t *uhr, *tagZeile;
static lv_style_t flaeche, gedruecktStil;
static uint32_t letzteZeileVomMac = 0;
static bool verbunden = false;
static uint32_t letzteBeruehrung = 0;

// Name and icon of a key come from the Mac. Icons stay in flash, so they only travel over the cable once.
#define ICON_SIZE 88
#define ICON_BYTES (ICON_SIZE * ICON_SIZE * 3)  // RGB565, then one byte alpha per pixel

// Two pages keep swiping short. Memory is not the limit: an icon needs 24 KB, 3.5 MB of flash are there.
#define MAX_PAGES 2
#define MAX_KEYS (MAX_PAGES * ANZAHL)

struct Belegung {
  char name[41];  // empty = no key here
  char icon[9];  // FNV-1a hash of the data, "-" = none
  bool da;       // icon is loaded
  uint8_t versuche;
  uint16_t summe;  // checksum of its K line
  uint8_t *daten;
  lv_image_dsc_t bild;
};
static Belegung *belegung;    // MAX_KEYS of them. Only nine tiles exist, they show the open page.
static int tastenSeite = 0;   // which page of keys the tiles show
static int seitenAnzahl = 1;
static lv_obj_t *punkte[MAX_PAGES + 1];
static lv_obj_t *keineTasten;

static lv_obj_t *textBauen(lv_obj_t *in, const lv_font_t *schrift, uint32_t farbe, const char *text) {
  lv_obj_t *l = lv_label_create(in);
  lv_obj_set_style_text_font(l, schrift, 0);
  lv_obj_set_style_text_color(l, lv_color_hex(farbe), 0);
  lv_label_set_text(l, text);
  return l;
}

static lv_obj_t *feldBauen(lv_obj_t *in, int x, int y, int b, int h, int rund) {
  lv_obj_t *f = lv_obj_create(in);
  lv_obj_add_style(f, &flaeche, 0);
  lv_obj_add_style(f, &gedruecktStil, LV_STATE_PRESSED);
  lv_obj_set_style_radius(f, rund, 0);
  lv_obj_set_pos(f, x, y);
  lv_obj_set_size(f, b, h);
  lv_obj_remove_flag(f, LV_OBJ_FLAG_SCROLLABLE);
  return f;
}

// Farbe auf der dunklen Flaeche, anteil 0 bis 255. Fertig gemischt zeichnet schneller als durchsichtig.
static lv_color_t gemischt(uint32_t farbe, uint8_t anteil) {
  return lv_color_mix(lv_color_hex(farbe), lv_color_hex(FLAECHE), anteil);
}

static void sichtbar(lv_obj_t *o, bool ja) {
  if (ja == !lv_obj_has_flag(o, LV_OBJ_FLAG_HIDDEN)) return;
  if (ja) lv_obj_remove_flag(o, LV_OBJ_FLAG_HIDDEN);
  else lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN);
}

static void textWennNeu(lv_obj_t *l, const char *text) {
  if (strcmp(lv_label_get_text(l), text) != 0) lv_label_set_text(l, text);
}

static void rahmenSetzen(lv_obj_t *feld, Zustand z, lv_color_t ruhe) {
  lv_obj_set_style_border_color(feld, z == GUT ? lv_color_hex(GRUEN) : z == SCHLECHT ? lv_color_hex(ROT)
                                      : z == WARTET ? lv_color_hex(HELL) : ruhe, 0);
  lv_obj_set_style_border_width(feld, z == RUHE ? 1 : 3, 0);
}

// ---- Seite 2: neun Tasten fuer den Mac

static void zustandSetzen(int i, Zustand z) {
  kacheln[i].zustand = z;
  kacheln[i].seit = millis();
  rahmenSetzen(kacheln[i].feld, z, lv_color_hex(RAND));
}

static void tasteAusloesen(int i) {
  if (lv_obj_has_flag(kacheln[i].feld, LV_OBJ_FLAG_HIDDEN)) return;
  if (kacheln[i].zustand == WARTET) return;  // laeuft schon
  if (!verbunden) {
    zustandSetzen(i, SCHLECHT);
    return;
  }
  zustandSetzen(i, WARTET);
  Serial.printf("KEY %d\n", tastenSeite * ANZAHL + i + 1);
}

static void seiteZeigen(int seite);
static void blaettern(int platz);

static void ausschalten() {
  lichtSetzen(false);
  if (offeneSeite == TASTEN) seiteZeigen(SITZUNGEN);  // beim Wecken gleich die Sitzungen sehen
}

static void tastenBauen(lv_obj_t *in) {
  lv_obj_t *aus = feldBauen(in, 114, 8, 100, 42, 14);
  lv_obj_set_ext_click_area(aus, 6);
  lv_obj_add_event_cb(aus, [](lv_event_t *) { ausschalten(); }, LV_EVENT_CLICKED, nullptr);
  // Mond: helle Scheibe, daneben eine in der Farbe des Knopfs, die ein Stueck verdeckt
  const uint32_t scheiben[2] = {HELL, FLAECHE};
  for (int i = 0; i < 2; i++) {
    lv_obj_t *s = lv_obj_create(aus);
    lv_obj_set_size(s, 18, 18);
    lv_obj_set_pos(s, 18 + i * 7, 11 - i * 4);
    lv_obj_set_style_radius(s, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_border_width(s, 0, 0);
    lv_obj_set_style_bg_color(s, lv_color_hex(scheiben[i]), 0);
    lv_obj_remove_flag(s, (lv_obj_flag_t)(LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE));
  }
  lv_obj_align(textBauen(aus, &schrift_klein, HELL, "Off"), LV_ALIGN_LEFT_MID, 48, 0);
  uhr = textBauen(in, &schrift_gross, HELL, "");
  lv_obj_set_pos(uhr, 16, 12);
  tagZeile = textBauen(in, &schrift_klein, NEBEN, "");
  lv_obj_align(tagZeile, LV_ALIGN_TOP_RIGHT, -16, 20);
  for (int i = 0; i < ANZAHL; i++) {
    lv_obj_t *k = feldBauen(in, 12 + (i % 3) * 154, 58 + (i / 3) * 135, 148, 129, 16);
    kacheln[i].feld = k;
    lv_obj_add_event_cb(k, [](lv_event_t *e) { tasteAusloesen((int)(intptr_t)lv_event_get_user_data(e)); },
                        LV_EVENT_CLICKED, (void *)(intptr_t)i);
    Kachel &t = kacheln[i];
    t.anzeige = lv_image_create(k);
    lv_obj_align(t.anzeige, LV_ALIGN_CENTER, 0, -14);
    lv_obj_add_flag(t.anzeige, LV_OBJ_FLAG_HIDDEN);
    t.name = textBauen(k, &schrift_klein, HELL, "");
    lv_label_set_long_mode(t.name, LV_LABEL_LONG_MODE_DOTS);
    lv_obj_set_size(t.name, 136, lv_font_get_line_height(&schrift_klein));
    lv_obj_set_style_text_align(t.name, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_align(t.name, LV_ALIGN_CENTER, 0, 0);
    zustandSetzen(i, RUHE);
    lv_obj_add_flag(k, LV_OBJ_FLAG_HIDDEN);
  }
  keineTasten = textBauen(in, &schrift_klein, NEBEN, "No keys on this page yet.\nChoose them in the settings on your Mac.");
  lv_obj_set_style_text_align(keineTasten, LV_TEXT_ALIGN_CENTER, 0);
  lv_obj_align(keineTasten, LV_ALIGN_CENTER, 0, 0);
  marke = textBauen(in, &schrift_klein, 0x1A1204, "");
  lv_obj_set_style_bg_color(marke, lv_color_hex(GELB), 0);
  lv_obj_set_style_bg_opa(marke, LV_OPA_COVER, 0);
  lv_obj_set_style_radius(marke, LV_RADIUS_CIRCLE, 0);
  lv_obj_set_style_pad_hor(marke, 9, 0);
  lv_obj_set_style_pad_ver(marke, 3, 0);
  lv_obj_set_pos(marke, 222, 15);
  lv_obj_add_flag(marke, LV_OBJ_FLAG_CLICKABLE);  // straight to the sessions, however many pages away
  lv_obj_set_ext_click_area(marke, 12);
  lv_obj_add_event_cb(marke, [](lv_event_t *) { blaettern(1); }, LV_EVENT_CLICKED, nullptr);
  lv_obj_add_flag(marke, LV_OBJ_FLAG_HIDDEN);
}

static void iconPfad(char *ziel, size_t platz, const char *icon) { snprintf(ziel, platz, "/icons/%s", icon); }

// Puts key n (from 0) on its tile, if its page is the one the tiles show.
static void tasteZeigen(int n) {
  if (n / ANZAHL != tastenSeite) return;
  Belegung &t = belegung[n];
  Kachel &k = kacheln[n % ANZAHL];
  textWennNeu(k.name, t.name);
  sichtbar(k.feld, t.name[0] != 0);
  if (t.da) {
    lv_image_cache_drop(&t.bild);
    lv_image_set_src(k.anzeige, &t.bild);
    lv_obj_invalidate(k.anzeige);
  }
  sichtbar(k.anzeige, t.da);
  lv_obj_align(k.name, LV_ALIGN_CENTER, 0, t.da ? 43 : 0);
}

static void tastenSeiteZeigen(int seite) {
  if (seite != tastenSeite)
    for (int i = 0; i < ANZAHL; i++) zustandSetzen(i, RUHE);  // the colored frame belongs to the other key
  tastenSeite = seite;
  bool leerAlle = true;
  for (int i = 0; i < ANZAHL; i++) {
    tasteZeigen(seite * ANZAHL + i);
    leerAlle = leerAlle && !belegung[seite * ANZAHL + i].name[0];
  }
  sichtbar(keineTasten, leerAlle);
}

static bool platzFuerIcon(Belegung &t) {
  if (t.daten) return true;
  t.daten = (uint8_t *)heap_caps_calloc(1, ICON_BYTES, MALLOC_CAP_SPIRAM);
  t.bild.header.magic = LV_IMAGE_HEADER_MAGIC;
  t.bild.header.cf = LV_COLOR_FORMAT_RGB565A8;
  t.bild.header.w = t.bild.header.h = ICON_SIZE;
  t.bild.header.stride = ICON_SIZE * 2;
  t.bild.data_size = ICON_BYTES;
  t.bild.data = t.daten;
  return t.daten != nullptr;
}

static bool iconLaden(Belegung &t) {
  char pfad[24];
  iconPfad(pfad, sizeof(pfad), t.icon);
  if (!LittleFS.exists(pfad) || !platzFuerIcon(t)) return false;
  File f = LittleFS.open(pfad, "r");
  const bool ok = f && f.size() == ICON_BYTES && f.read(t.daten, ICON_BYTES) == ICON_BYTES;
  f.close();
  return ok;
}

static void iconBitten(Belegung &t) {
  if (t.versuche >= 3) return;  // bad cable: do not ask forever
  t.versuche++;
  Serial.printf("ICON? %s\n", t.icon);
}

static void tasteBelegen(char *zeile, uint16_t summe) {  // "3 0a1b2c3d\tMail"
  char *icon = nullptr, *name = strchr(zeile, '\t');
  const int n = (int)strtol(zeile, &icon, 10) - 1;
  if (n < 0 || n >= MAX_KEYS || *icon != ' ' || !name) return;
  icon++;
  *name++ = 0;
  if (strcmp(icon, "-") != 0 && (strlen(icon) != 8 || strspn(icon, "0123456789abcdef") != 8)) return;
  Belegung &t = belegung[n];
  strlcpy(t.name, name, sizeof(t.name));
  t.summe = summe;
  if (strcmp(t.icon, icon) != 0) {
    strlcpy(t.icon, icon, sizeof(t.icon));
    t.da = icon[0] != '-' && iconLaden(t);
  }
  tasteZeigen(n);
  t.versuche = 0;
  if (!t.da && icon[0] != '-') iconBitten(t);
}

static void belegungFertig(int neueAnzahl) {
  seitenAnzahl = neueAnzahl;
  for (int n = seitenAnzahl * ANZAHL; n < MAX_KEYS; n++) {
    Belegung &t = belegung[n];
    t.name[0] = 0;
    strcpy(t.icon, "-");
    t.da = false;
    t.summe = 0;
  }
  tastenSeiteZeigen(tastenSeite < seitenAnzahl ? tastenSeite : seitenAnzahl - 1);
  seiteZeigen(offeneSeite);  // the dots
  // The tiles no longer point to pages that are gone, now their memory can go too
  for (int n = seitenAnzahl * ANZAHL; n < MAX_KEYS; n++) {
    Belegung &t = belegung[n];
    if (!t.daten) continue;
    for (auto &k : kacheln)
      if (lv_image_get_src(k.anzeige) == &t.bild) lv_image_set_src(k.anzeige, nullptr);
    lv_image_cache_drop(&t.bild);
    heap_caps_free(t.daten);
    t.daten = nullptr;
  }
  // Throw away icons nobody uses any more. Collect first, deleting while listing is not safe.
  static char weg[MAX_KEYS][9];
  int anzahl = 0;
  File ordner = LittleFS.open("/icons");
  for (File f = ordner.openNextFile(); f && anzahl < MAX_KEYS; f = ordner.openNextFile()) {
    bool gebraucht = false;
    for (int n = 0; n < MAX_KEYS; n++) gebraucht = gebraucht || strcmp(belegung[n].icon, f.name()) == 0;
    if (!gebraucht && strlen(f.name()) == 8) strcpy(weg[anzahl++], f.name());
  }
  ordner.close();
  for (int i = 0; i < anzahl; i++) {
    char pfad[24];
    iconPfad(pfad, sizeof(pfad), weg[i]);
    LittleFS.remove(pfad);
  }
}

static uint8_t *iconEingang = nullptr;
static size_t iconStand = 0;  // so viel ist schon da
static char iconName[9] = "";

static void iconStueck(char *zeile) {  // "0a1b2c3d 768 <base64>"
  if (strlen(zeile) < 12 || zeile[8] != ' ') return;
  zeile[8] = 0;
  char *text = nullptr;
  const size_t ab = strtoul(zeile + 9, &text, 10);
  if (!text || *text != ' ') return;
  text++;
  if (!iconEingang) iconEingang = (uint8_t *)heap_caps_malloc(ICON_BYTES, MALLOC_CAP_SPIRAM);
  if (ab == 0) {
    strlcpy(iconName, zeile, sizeof(iconName));
    iconStand = 0;
  }
  size_t neu = 0;
  if (!iconEingang || strcmp(iconName, zeile) != 0 || ab != iconStand ||
      mbedtls_base64_decode(iconEingang + iconStand, ICON_BYTES - iconStand, &neu, (const uint8_t *)text, strlen(text)) != 0) {
    iconName[0] = 0;  // a piece is missing or damaged, IEND asks again
    return;
  }
  iconStand += neu;
}

static void iconFertig(const char *icon) {
  uint32_t h = 0x811C9DC5;
  for (size_t i = 0; iconEingang && i < iconStand; i++) h = (h ^ iconEingang[i]) * 0x01000193;
  char soll[9];
  snprintf(soll, sizeof(soll), "%08x", (unsigned)h);
  const bool ok = iconStand == ICON_BYTES && strcmp(iconName, icon) == 0 && strcmp(soll, icon) == 0;
  bool gebraucht = false;
  for (int n = 0; n < MAX_KEYS; n++) {
    Belegung &t = belegung[n];
    if (strcmp(t.icon, icon) != 0 || t.da) continue;
    if (!ok) {
      iconBitten(t);
      return;
    }
    gebraucht = true;
    if (!platzFuerIcon(t)) continue;
    memcpy(t.daten, iconEingang, ICON_BYTES);
    t.da = true;
    tasteZeigen(n);
  }
  if (gebraucht) {
    char pfad[24];
    iconPfad(pfad, sizeof(pfad), icon);
    File f = LittleFS.open(pfad, "w", true);
    if (f) f.write(iconEingang, ICON_BYTES);
    f.close();
  }
  iconName[0] = 0;
  iconStand = 0;
}

// ---- Seite 1: jede Claude-Sitzung ist eine Taste, neun auf einmal, darunter die Limits

struct Sitzung {
  char kennung[9];
  char zustand;  // F, W, L, G, R wie in core.py, dazu X = Antwort ist raus
  uint8_t farbe;  // 1 bis 9 aus SESSION_COLORS, 0 = keine
  char zeit[20];
  char name[72];
  uint16_t summe;  // Anteil an der Pruefsumme, samt Frage
};

struct Wahl {
  char k;
  char text[92];
};

struct Frage {
  char kennung[9];
  char nr[9];
  char art;  // e = Erlaubnis, f = Auswahl, m = nur am Mac
  char titel[80];
  char text[820];
  char hinweis[240];
  int anzahl;
  Wahl wahl[4];
};

struct Taste {
  lv_obj_t *feld, *strich, *lauf, *zeit, *name, *schild, *schildText;
  Sitzung gezeigt;
  Zustand rueckmeldung;
  uint32_t seit;
};

static Sitzung sitzungen[MAX_SITZUNGEN], neue[MAX_SITZUNGEN];
static int anzahlSitzungen = 0, anzahlNeue = 0;
static Frage *fragen, *neueFragen;  // je MAX_FRAGEN, im Zusatzspeicher
static int anzahlFragen = 0, anzahlNeueFragen = 0;
static Sitzung basis[MAX_SITZUNGEN];  // letzte heil angekommene Liste, darauf bezieht sich TEIL
static Frage *basisFragen;
static int anzahlBasis = 0, anzahlBasisFragen = 0;
static int32_t basisSumme = -1;  // -1 = keine
static bool neueListe = false, listeDa = false, neueListeDa = false;
static uint16_t neueSumme = 0;
static int32_t gezeigteSumme = -1;  // Liste ist uebernommen, aber noch nicht als gezeichnet gemeldet
static Taste tasten[ANZAHL];
static int gruppe = 0;  // welche neun Sitzungen zu sehen sind
static lv_obj_t *leer, *gruppenPunkte[MAX_SITZUNGEN / ANZAHL];
static lv_obj_t *limitFeld[2], *limitName[2], *limitText[2], *limitBalken[2];
static uint32_t letztesSortieren = 0;
static bool tippGilt = false;

#define RASTER_HOEHE 408  // darunter stehen die Limits, die bleiben beim Rollen stehen

static uint32_t farbeVon(char z) {
  return z == 'F' ? ROT : z == 'W' ? GELB : z == 'L' ? BLAU : z == 'G' ? GRUEN : 0x5A6070;
}

static uint32_t grundfarbe(const Sitzung &s) {
  return s.farbe ? SESSION_COLORS[s.farbe - 1] : FLAECHE;
}

// Aufgehellte Farbe, anteil 0 (unveraendert) bis 255 (weiss)
static lv_color_t heller(uint32_t farbe, uint8_t anteil) {
  return lv_color_mix(lv_color_white(), lv_color_hex(farbe), anteil);
}

static void tastenRahmen(int i, Zustand z) {
  tasten[i].rueckmeldung = z;
  tasten[i].seit = millis();
  const Sitzung &s = tasten[i].gezeigt;
  const bool laut = s.zustand == 'F' || s.zustand == 'W';
  rahmenSetzen(tasten[i].feld, z, laut ? lv_color_hex(farbeVon(s.zustand))
                                  : s.farbe ? heller(grundfarbe(s), 60) : lv_color_hex(RAND));
  // Muss auf jeder Farbe auffallen. Liegt aussen um die Taste, damit der Inhalt nicht verrutscht.
  lv_obj_set_style_outline_color(tasten[i].feld, lv_color_hex(farbeVon(s.zustand)), 0);
  lv_obj_set_style_outline_width(tasten[i].feld, z == RUHE && laut ? 3 : 0, 0);
}

static Frage *frageZu(const char *kennung) {
  for (int i = 0; i < anzahlFragen; i++)
    if (strcmp(fragen[i].kennung, kennung) == 0) return &fragen[i];
  return nullptr;
}

static void frageOeffnen(const char *kennung);

static void sitzungAusloesen(int i) {
  if (i + gruppe * ANZAHL >= anzahlSitzungen || tasten[i].rueckmeldung == WARTET) return;
  if (!verbunden) {
    tastenRahmen(i, SCHLECHT);
    return;
  }
  const Sitzung &s = sitzungen[i + gruppe * ANZAHL];
  if (s.zustand == 'F' && frageZu(s.kennung)) {
    frageOeffnen(s.kennung);
    return;
  }
  tastenRahmen(i, WARTET);
  Serial.printf("JUMP %s\n", s.kennung);
}

static void tasteFuellen(int i) {
  Taste &t = tasten[i];
  const int n = i + gruppe * ANZAHL;
  if (n >= anzahlSitzungen) {
    sichtbar(t.feld, false);
    t.gezeigt.kennung[0] = 0;
    return;
  }
  const Sitzung &s = sitzungen[n];
  const bool anders = strcmp(t.gezeigt.kennung, s.kennung) != 0;
  if (anders || t.gezeigt.zustand != s.zustand || t.gezeigt.farbe != s.farbe) {
    const char z = s.zustand;
    const bool ruht = z == 'R' || z == 'X', laut = z == 'F' || z == 'W';
    const uint32_t f = farbeVon(z), grund = grundfarbe(s);
    // Die Flaeche sagt, welche Sitzung es ist. Was sie gerade tut, sagen Schild, Rahmen und Lauflicht.
    lv_obj_set_style_bg_color(t.feld, lv_color_hex(grund), 0);
    lv_obj_set_style_bg_color(t.strich, heller(grund, z == 'L' ? 50 : s.farbe ? 110 : 35), 0);
    lv_obj_set_style_text_color(t.zeit, s.farbe ? heller(grund, 200) : lv_color_hex(NEBEN), 0);
    lv_obj_set_style_text_color(t.name, lv_color_hex(z == 'R' ? 0xB4B9C6 : HELL), 0);
    lv_obj_set_style_bg_color(t.schild, laut ? lv_color_hex(f) : s.farbe ? lv_color_hex(FLAECHE) : gemischt(f, 62), 0);
    lv_obj_set_style_text_color(t.schildText, laut ? lv_color_hex(0x1A1204) : ruht ? lv_color_hex(NEBEN)
                                              : lv_color_mix(lv_color_hex(f), lv_color_white(), 190), 0);
    lv_label_set_text(t.schildText, z == 'F' ? "QUESTION" : z == 'W' ? "WAITING" : z == 'L' ? "WORKING"
                                    : z == 'G' ? "DONE" : z == 'X' ? "SENT" : "IDLE");
    sichtbar(t.lauf, z == 'L');
    t.gezeigt = s;
    tastenRahmen(i, RUHE);
  }
  t.gezeigt = s;
  textWennNeu(t.name, s.name);
  textWennNeu(t.zeit, s.zeit);
  sichtbar(t.feld, true);
}

static void tastenFuellen() {
  for (int i = 0; i < ANZAHL; i++) tasteFuellen(i);
  const int gruppen = (anzahlSitzungen + ANZAHL - 1) / ANZAHL;
  for (int i = 0; i < MAX_SITZUNGEN / ANZAHL; i++) {
    sichtbar(gruppenPunkte[i], gruppen > 1 && i < gruppen);
    lv_obj_align(gruppenPunkte[i], LV_ALIGN_TOP_RIGHT, -3, RASTER_HOEHE / 2 + 6 - gruppen * 7 + i * 14);
    lv_obj_set_style_bg_color(gruppenPunkte[i], lv_color_hex(i == gruppe ? HELL : 0x4A4F5C), 0);
  }
}

static void sprungAntwort(const char *kennung, Zustand z);
static void frageNachziehen();

static void listeAnzeigen() {
  // Nicht unter dem Finger umsortieren
  if (!neueListe || millis() - letzteBeruehrung < 1200) return;
  for (int i = 0; i < ANZAHL; i++)
    if (tasten[i].rueckmeldung != RUHE) return;
  neueListe = false;
  if (neueListeDa) gezeigteSumme = neueSumme;
  listeDa = neueListeDa;
  // Aus basis, nicht aus neue: dort kommt vielleicht gerade schon die naechste Liste an
  bool gleich = anzahlSitzungen == anzahlBasis;
  for (int i = 0; gleich && i < anzahlBasis; i++) gleich = strcmp(sitzungen[i].kennung, basis[i].kennung) == 0;
  if (!gleich) letztesSortieren = millis();
  anzahlSitzungen = anzahlBasis;
  memcpy(sitzungen, basis, sizeof(sitzungen));
  anzahlFragen = anzahlBasisFragen;
  memcpy(fragen, basisFragen, sizeof(Frage) * MAX_FRAGEN);

  if (gruppe * ANZAHL >= anzahlSitzungen) gruppe = 0;
  tastenFuellen();
  int brauchen = 0;
  for (int i = 0; i < anzahlSitzungen; i++) brauchen += sitzungen[i].zustand == 'F' || sitzungen[i].zustand == 'W';
  textWennNeu(leer, listeDa ? "No Claude Code session open" : "No sessions yet");
  sichtbar(leer, anzahlSitzungen == 0);
  lv_label_set_text_fmt(marke, "%d", brauchen);
  sichtbar(marke, brauchen > 0);
  frageNachziehen();
}

static void limitsSetzen(char *text) {  // "\t42|5 hours\t17|Week", also none or only one
  for (int i = 0; i < 2; i++) {
    char *teil = text ? strchr(text, '\t') : nullptr;
    char *name = teil ? strchr(teil, '|') : nullptr;
    text = teil ? strchr(teil + 1, '\t') : nullptr;
    sichtbar(limitFeld[i], name != nullptr);
    if (!name) continue;
    *name++ = 0;
    char label[24];
    strlcpy(label, name, LV_MIN(sizeof(label), text ? (size_t)(text - name + 1) : sizeof(label)));
    const int w = constrain(atoi(teil + 1), -1, 100);
    char wert[8];
    if (w < 0) strcpy(wert, "–");
    else snprintf(wert, sizeof(wert), "%d %%", w);
    textWennNeu(limitName[i], label);
    if (strcmp(lv_label_get_text(limitText[i]), wert) == 0) continue;
    lv_label_set_text(limitText[i], wert);
    lv_obj_set_width(limitBalken[i], w <= 0 ? 0 : LV_MAX(6, w * 195 / 100));
    lv_obj_set_style_bg_color(limitBalken[i], lv_color_hex(w >= 90 ? ROT : w >= 70 ? GELB : BLAU), 0);
  }
}

static lv_obj_t *balkenBauen(lv_obj_t *in, int x, int y, int b, int h, lv_color_t farbe) {
  lv_obj_t *o = lv_obj_create(in);
  lv_obj_set_pos(o, x, y);
  lv_obj_set_size(o, b, h);
  lv_obj_set_style_radius(o, h > 8 ? 8 : h / 2, 0);
  lv_obj_set_style_border_width(o, 0, 0);
  lv_obj_set_style_pad_all(o, 0, 0);
  lv_obj_set_style_bg_color(o, farbe, 0);
  lv_obj_remove_flag(o, (lv_obj_flag_t)(LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE));
  return o;
}

static void sitzungenBauen(lv_obj_t *in) {
  for (int i = 0; i < ANZAHL; i++) {
    Taste &t = tasten[i];
    t.feld = feldBauen(in, 12 + (i % 3) * 154, 10 + (i / 3) * 134, 148, 128, 16);
    t.gezeigt.kennung[0] = 0;
    lv_obj_add_flag(t.feld, LV_OBJ_FLAG_HIDDEN);
    // Kein Sprung, wenn die Taste gerade erst unter den Finger gerutscht ist
    lv_obj_add_event_cb(t.feld, [](lv_event_t *) { tippGilt = millis() - letztesSortieren > 400; }, LV_EVENT_PRESSED, nullptr);
    lv_obj_add_event_cb(t.feld, [](lv_event_t *e) {
      if (tippGilt) sitzungAusloesen((int)(intptr_t)lv_event_get_user_data(e));
    }, LV_EVENT_CLICKED, (void *)(intptr_t)i);

    t.strich = balkenBauen(t.feld, 14, 0, 118, 4, lv_color_hex(BLAU));
    t.lauf = balkenBauen(t.strich, 0, 0, 40, 4, lv_color_hex(HELL));
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, t.lauf);
    lv_anim_set_values(&a, -40, 118);
    lv_anim_set_duration(&a, 1500);
    lv_anim_set_repeat_count(&a, LV_ANIM_REPEAT_INFINITE);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_in_out);
    lv_anim_set_exec_cb(&a, [](void *o, int32_t x) {
      if (!lv_obj_has_flag((lv_obj_t *)o, LV_OBJ_FLAG_HIDDEN)) lv_obj_set_x((lv_obj_t *)o, x);
    });
    lv_anim_start(&a);

    t.zeit = textBauen(t.feld, &schrift_klein, NEBEN, "");
    lv_obj_set_pos(t.zeit, 12, 11);
    t.name = textBauen(t.feld, &schrift_mittel, HELL, "");
    lv_label_set_long_mode(t.name, LV_LABEL_LONG_MODE_DOTS);
    lv_obj_set_style_text_line_space(t.name, -3, 0);
    lv_obj_set_pos(t.name, 12, 34);
    lv_obj_set_size(t.name, 126, lv_font_get_line_height(&schrift_mittel) * 2 - 3);
    t.schild = balkenBauen(t.feld, 10, 93, 126, 25, lv_color_hex(BLAU));
    t.schildText = textBauen(t.schild, &schrift_klein, HELL, "");
    lv_obj_center(t.schildText);
    tastenRahmen(i, RUHE);
  }
  for (int i = 0; i < 2; i++) {
    lv_obj_t *f = feldBauen(in, 12 + i * 231, 412, 225, 50, 14);
    lv_obj_remove_flag(f, LV_OBJ_FLAG_CLICKABLE);
    limitFeld[i] = f;
    lv_obj_add_flag(f, LV_OBJ_FLAG_HIDDEN);
    limitName[i] = textBauen(f, &schrift_klein, NEBEN, "");
    lv_obj_set_pos(limitName[i], 14, 8);
    limitText[i] = textBauen(f, &schrift_mittel, HELL, "–");
    lv_obj_align(limitText[i], LV_ALIGN_TOP_RIGHT, -14, 5);
    lv_obj_t *spur = balkenBauen(f, 14, 36, 195, 6, lv_color_hex(0x2C303B));
    limitBalken[i] = balkenBauen(spur, 0, 0, 0, 6, lv_color_hex(BLAU));
  }
  for (auto &p : gruppenPunkte) {
    p = balkenBauen(in, 0, 0, 6, 6, lv_color_hex(HELL));
    lv_obj_add_flag(p, LV_OBJ_FLAG_HIDDEN);
  }
  leer = textBauen(in, &schrift_klein, NEBEN, "No sessions yet");
  lv_obj_align(leer, LV_ALIGN_CENTER, 0, -30);
}

// ---- Blaettern
// LVGL braucht fuer ein ganzes Bild rund 0,1 Sekunden, das waere beim Schieben zu langsam.
// Darum wird die neue Ansicht einmal fertig gezeichnet und dann nur noch als Bild geschoben.

static uint32_t schiebeBilder = 0, schiebeZeit = 0;  // fuer INFO

static void seiteZeigen(int seite) {
  offeneSeite = seite;
  for (int i = 1; i <= 3; i++) sichtbar(seiten[i], seite == i);
  for (int i = 0; i <= MAX_PAGES; i++) {
    sichtbar(punkte[i], seite != FRAGE && i <= seitenAnzahl);
    lv_obj_align(punkte[i], LV_ALIGN_BOTTOM_MID, (2 * i - seitenAnzahl) * 7, -5);
    lv_obj_set_style_bg_color(punkte[i], lv_color_hex(i == (seite == TASTEN ? 1 + tastenSeite : 0) ? HELL : 0x4A4F5C), 0);
  }
}

// Places from left to right: 1 = sessions, 2 and up = pages with keys. A question is 0, it lies on top.
static int offenerPlatz() { return offeneSeite == FRAGE ? 0 : offeneSeite == TASTEN ? 2 + tastenSeite : 1; }

static void platzZeigen(int platz) {
  if (platz >= 2) tastenSeiteZeigen(platz - 2);
  seiteZeigen(platz >= 2 ? TASTEN : SITZUNGEN);
}

// Dreht ein ganzes Bild in Bloecken (beide Seiten liegen im langsamen Speicher).
static void ganzesBildDrehen(uint16_t *glas, const uint16_t *bild) {
  const int block = 32;
  for (int bx = 0; bx < BREITE; bx += block)
    for (int by = 0; by < HOEHE; by += block)
      for (int x = bx; x < bx + block && x < BREITE; x++) {
        uint16_t *z = glasZeile(glas, x);
        for (int y = by; y < by + block && y < HOEHE; y++) z[y] = bild[y * BREITE + x];
      }
}

// richtung = wohin der Finger wischt. aendern() baut die neue Ansicht um.
static void uebergang(lv_dir_t richtung, void (*aendern)(int), int wert) {
  static uint16_t *alt = nullptr, *ziel = nullptr;
  static lv_draw_buf_t *neu = nullptr;
  uint16_t *schirm = gfx->getFramebuffer();
  if (!alt) alt = (uint16_t *)heap_caps_malloc(BREITE * HOEHE * 2, MALLOC_CAP_SPIRAM);
  if (!ziel) ziel = (uint16_t *)heap_caps_malloc(BREITE * HOEHE * 2, MALLOC_CAP_SPIRAM);
  if (!neu) neu = lv_draw_buf_create(BREITE, HOEHE, LV_COLOR_FORMAT_RGB565, BREITE * 2);
  if (alt && schirm) memcpy(alt, schirm, BREITE * HOEHE * 2);
  aendern(wert);
  if (!alt || !ziel || !neu || !schirm ||
      lv_snapshot_take_to_draw_buf(lv_screen_active(), LV_COLOR_FORMAT_RGB565, neu) != LV_RESULT_OK)
    return;  // dann eben ohne Bewegung
  ganzesBildDrehen(ziel, (const uint16_t *)neu->data);

  const uint32_t start = millis(), dauer = 260;
  schiebeBilder = 0;
  for (bool fertig = false; !fertig;) {
    float r = (millis() - start) / (float)dauer;
    if (r >= 1) { r = 1; fertig = true; }
    const float rest = (1 - r) * (1 - r) * (1 - r);  // schnell los, weich ankommen
    if (richtung == LV_DIR_LEFT || richtung == LV_DIR_RIGHT) {
      // Seitlich schieben heisst auf dem gedrehten Glas: ganze Zeilen nach unten oder oben.
      const int weg = BREITE - (int)(BREITE * rest);
      const size_t vorn = (size_t)weg * BREITE, hinten = (size_t)(HOEHE - weg) * BREITE;
      if (richtung == LV_DIR_LEFT) {
        memcpy(schirm, ziel + hinten, vorn * 2);
        memcpy(schirm + vorn, alt, hinten * 2);
      } else {
        memcpy(schirm, alt + vorn, hinten * 2);
        memcpy(schirm + hinten, ziel, vorn * 2);
      }
    } else {
      // Hoch und runter: innerhalb jeder Glaszeile. Die Limits unten bleiben stehen.
      const int g = RASTER_HOEHE, weg = g - (int)(g * rest);
      for (int i = 0; i < HOEHE; i++) {
        uint16_t *z = schirm + i * BREITE;
        const uint16_t *a = alt + i * BREITE, *n = ziel + i * BREITE;
        if (richtung == LV_DIR_TOP) {
          memcpy(z, a + weg, (g - weg) * 2);
          memcpy(z + g - weg, n, weg * 2);
        } else {
          memcpy(z, n + g - weg, weg * 2);
          memcpy(z + weg, a, (g - weg) * 2);
        }
      }
    }
    schiebeBilder++;
    delay(1);
  }
  schiebeZeit = millis() - start;
}

static void blaettern(int platz) {
  if (platz < 1 || platz > 1 + seitenAnzahl || platz == offenerPlatz()) return;
  const bool weiter = offeneSeite != FRAGE && platz > offenerPlatz();
  uebergang(weiter ? LV_DIR_LEFT : LV_DIR_RIGHT, platzZeigen, platz);
}

static void gruppeZeigen(int neu) {
  gruppe = neu;
  letztesSortieren = millis();
  tastenFuellen();
}

static void beiWischen(lv_event_t *) {
  const lv_dir_t richtung = lv_indev_get_gesture_dir(lv_indev_active());
  lv_indev_wait_release(lv_indev_active());  // das Loslassen ist kein Tipp auf eine Taste
  if (offeneSeite == FRAGE) {
    if (richtung == LV_DIR_RIGHT) blaettern(1);
  } else if (richtung == LV_DIR_LEFT || richtung == LV_DIR_RIGHT) {
    blaettern(offenerPlatz() + (richtung == LV_DIR_LEFT ? 1 : -1));
  } else if (offeneSeite == SITZUNGEN) {
    const int neu = gruppe + (richtung == LV_DIR_TOP ? 1 : -1);
    if (neu >= 0 && neu * ANZAHL < anzahlSitzungen) uebergang(richtung, gruppeZeigen, neu);
  }
}

// ---- Seite 3: eine Frage beantworten

static Frage karte;  // was gerade zu sehen ist (Kopie, die Liste darf sich darunter aendern)
static lv_obj_t *frageName, *frageSchild, *frageSchildText, *frageBox, *frageTitel, *frageText, *frageHinweis;
static lv_obj_t *knopf[4], *knopfText[4], *terminalKnopf;
static uint32_t frageSeit = 0, antwortSeit = 0, leseZeit = 700;
static uint32_t terminalSeit = 0;
static Zustand antwortStand = RUHE;
static bool knopfGilt = false;
static char knopfNr[9] = "";  // question that was visible when the finger came down

static void frageSchildSetzen(const char *text, uint32_t farbe) {
  textWennNeu(frageSchildText, text);
  lv_obj_set_style_bg_color(frageSchild, lv_color_hex(farbe), 0);
}

static void antwortSetzen(Zustand z) {
  antwortStand = z;
  antwortSeit = millis();
  if (z == WARTET) frageSchildSetzen("SENDING", BLAU);
  else if (z == SCHLECHT) frageSchildSetzen("NOT SENT", ROT);
  else if (z == RUHE) frageSchildSetzen(karte.art == 'm' ? "ON YOUR MAC" : "QUESTION", ROT);
  for (int i = 0; i < 4; i++) lv_obj_set_style_opa(knopf[i], z == RUHE ? LV_OPA_COVER : LV_OPA_40, 0);
}

static void frageFuellen() {
  knopfGilt = false;  // a finger that is already down belongs to the card before
  const bool nurMac = karte.art == 'm' || karte.anzahl == 0;
  const int boxOben = 66, unten = HOEHE - 12, terminalHoehe = nurMac ? 84 : 56;
  int boxUnten = unten - terminalHoehe - 10;
  if (!nurMac) boxUnten -= karte.art == 'e' ? 100 : karte.anzahl * 58 + 2;

  lv_label_set_text(frageTitel, karte.titel);
  lv_label_set_text(frageHinweis, karte.hinweis);
  lv_label_set_text(frageText, karte.text);
  lv_obj_set_size(frageBox, 456, boxUnten - boxOben);
  sichtbar(frageHinweis, karte.hinweis[0] != 0);

  // Grosse Schrift, wenn es passt, sonst kleine. Passt auch die nicht, gibt es keine Knoepfe:
  // Was nicht ganz zu lesen ist, soll niemand erlauben.
  lv_point_t h = {0, 0}, g;
  if (karte.hinweis[0]) lv_text_get_size(&h, karte.hinweis, &schrift_klein, 0, 0, 424, LV_TEXT_FLAG_NONE);
  const int platz = boxUnten - boxOben - 42 - 14 - (h.y ? h.y + 8 : 0);
  const lv_font_t *schrift = &schrift_mittel;
  lv_text_get_size(&g, karte.text, schrift, 0, 0, 424, LV_TEXT_FLAG_NONE);
  if (g.y > platz) {
    schrift = &schrift_klein;
    lv_text_get_size(&g, karte.text, schrift, 0, 0, 424, LV_TEXT_FLAG_NONE);
    if (g.y > platz && !nurMac) {
      karte.art = 'm';
      karte.anzahl = 0;
      strlcpy(karte.titel, "Too long for the display, please read it on your Mac", sizeof(karte.titel));
      frageFuellen();
      return;
    }
  }
  lv_obj_set_style_text_font(frageText, schrift, 0);
  lv_obj_set_size(frageText, 424, LV_MIN(g.y, platz));
  lv_obj_align(frageHinweis, LV_ALIGN_BOTTOM_LEFT, 16, -12);

  for (int i = 0; i < 4; i++) {
    const bool da = !nurMac && i < karte.anzahl;
    sichtbar(knopf[i], da);
    if (!da) continue;
    const bool erlaubnis = karte.art == 'e';
    if (erlaubnis) {
      lv_obj_set_pos(knopf[i], 12 + i * 231, boxUnten + 10);
      lv_obj_set_size(knopf[i], 225, 90);
    } else {
      lv_obj_set_pos(knopf[i], 12, boxUnten + 10 + i * 58);
      lv_obj_set_size(knopf[i], 456, 50);
    }
    const uint32_t f = !erlaubnis ? BLAU : i == 0 ? GRUEN : ROT;
    lv_obj_set_style_bg_color(knopf[i], erlaubnis ? lv_color_hex(f) : gemischt(f, 90), 0);
    lv_obj_set_style_text_font(knopfText[i], erlaubnis ? &schrift_gross
                                             : strlen(karte.wahl[i].text) > 34 ? &schrift_klein : &schrift_mittel, 0);
    lv_obj_set_style_text_color(knopfText[i], lv_color_hex(erlaubnis ? 0x08140C : HELL), 0);
    lv_label_set_text(knopfText[i], karte.wahl[i].text);
  }
  lv_obj_set_pos(terminalKnopf, 12, unten - terminalHoehe);
  lv_obj_set_size(terminalKnopf, 456, terminalHoehe);
  rahmenSetzen(terminalKnopf, RUHE, gemischt(BLAU, 150));
  frageSeit = millis();
  leseZeit = 700;
  antwortSetzen(RUHE);
}

static void frageSeiteZeigen(int) {
  frageFuellen();
  seiteZeigen(FRAGE);
}

static void frageOeffnen(const char *kennung) {
  Frage *f = frageZu(kennung);
  if (!f) return;
  karte = *f;
  for (int i = 0; i < anzahlSitzungen; i++)
    if (strcmp(sitzungen[i].kennung, kennung) == 0) {
      const Sitzung &s = sitzungen[i];
      lv_label_set_text(frageName, s.name);
      lv_obj_set_style_border_color(frageBox, s.farbe ? lv_color_hex(grundfarbe(s)) : lv_color_hex(RAND), 0);
      lv_obj_set_style_border_width(frageBox, s.farbe ? 4 : 1, 0);
    }
  uebergang(LV_DIR_LEFT, frageSeiteZeigen, 0);
  frageSeit = millis();
}

// Neue Liste vom Mac: ist die gezeigte Frage noch offen, und ist es noch dieselbe?
static void frageNachziehen() {
  if (offeneSeite != FRAGE || antwortStand == WARTET) return;
  Frage *f = frageZu(karte.kennung);
  if (!f) {
    blaettern(1);
    letztesSortieren = millis();  // der Finger war vielleicht schon unterwegs zu einem Knopf
  } else if (strcmp(f->nr, karte.nr) != 0) {
    karte = *f;
    frageFuellen();
    leseZeit = 2000;  // die Frage hat sich unter dem Finger getauscht: erst lesen
    for (int i = 0; i < 4; i++) lv_obj_set_style_opa(knopf[i], LV_OPA_40, 0);
    if (karte.art != 'm') frageSchildSetzen("NEW QUESTION", GELB);
  }
}

static void antwortWaehlen(int i) {
  if (antwortStand != RUHE || i >= karte.anzahl) return;
  if (!verbunden) {
    antwortSetzen(SCHLECHT);
    return;
  }
  antwortSetzen(WARTET);
  lv_obj_set_style_opa(knopf[i], LV_OPA_COVER, 0);
  Serial.printf("ANSWER %s %s %c\n", karte.kennung, karte.nr, karte.wahl[i].k);
}

static void antwortQuittung(const char *nr, bool ok) {
  if (strcmp(nr, karte.nr) != 0 || antwortStand != WARTET) return;
  if (!ok) {
    antwortSetzen(SCHLECHT);
    return;
  }
  antwortStand = RUHE;
  for (int i = 0; i < anzahlSitzungen; i++)
    if (strcmp(sitzungen[i].kennung, karte.kennung) == 0) sitzungen[i].zustand = 'X';
  tastenFuellen();
  if (offeneSeite == FRAGE) blaettern(1);
}

static void sprungAntwort(const char *kennung, Zustand z) {
  for (int i = 0; i < ANZAHL; i++)
    if (strcmp(tasten[i].gezeigt.kennung, kennung) == 0) tastenRahmen(i, z);
  if (offeneSeite == FRAGE && strcmp(karte.kennung, kennung) == 0) {
    rahmenSetzen(terminalKnopf, z, gemischt(BLAU, 150));
    terminalSeit = millis();
  }
}

static void frageBauen(lv_obj_t *in) {
  lv_obj_t *zurueck = feldBauen(in, 12, 10, 92, 46, 14);
  lv_obj_center(textBauen(zurueck, &schrift_klein, HELL, "Back"));
  lv_obj_set_ext_click_area(zurueck, 8);
  lv_obj_add_event_cb(zurueck, [](lv_event_t *) { blaettern(1); }, LV_EVENT_CLICKED, nullptr);
  frageName = textBauen(in, &schrift_mittel, HELL, "");
  lv_label_set_long_mode(frageName, LV_LABEL_LONG_MODE_DOTS);
  lv_obj_set_pos(frageName, 118, 20);
  lv_obj_set_size(frageName, 200, lv_font_get_line_height(&schrift_mittel));
  frageSchild = balkenBauen(in, 0, 0, LV_SIZE_CONTENT, 28, lv_color_hex(ROT));
  lv_obj_set_style_pad_hor(frageSchild, 12, 0);
  lv_obj_align(frageSchild, LV_ALIGN_TOP_RIGHT, -12, 19);
  frageSchildText = textBauen(frageSchild, &schrift_klein, 0x1A0605, "QUESTION");
  lv_obj_align(frageSchildText, LV_ALIGN_LEFT_MID, 0, 0);

  frageBox = feldBauen(in, 12, 66, 456, 200, 16);
  lv_obj_remove_flag(frageBox, LV_OBJ_FLAG_CLICKABLE);
  frageTitel = textBauen(frageBox, &schrift_klein, NEBEN, "");
  lv_obj_set_pos(frageTitel, 16, 12);
  frageText = textBauen(frageBox, &schrift_mittel, HELL, "");
  lv_label_set_long_mode(frageText, LV_LABEL_LONG_MODE_DOTS);
  lv_obj_set_pos(frageText, 16, 42);
  frageHinweis = textBauen(frageBox, &schrift_klein, GELB, "");
  lv_label_set_long_mode(frageHinweis, LV_LABEL_LONG_MODE_WRAP);
  lv_obj_set_width(frageHinweis, 424);

  for (int i = 0; i < 4; i++) {
    knopf[i] = feldBauen(in, 12, 300, 225, 90, 16);
    lv_obj_set_style_border_width(knopf[i], 0, 0);
    knopfText[i] = textBauen(knopf[i], &schrift_mittel, HELL, "");
    lv_obj_center(knopfText[i]);
    // Erst nach einer kurzen Lesezeit: ein Doppeltipp auf die Sitzung darf nicht schon antworten
    lv_obj_add_event_cb(knopf[i], [](lv_event_t *) {
      knopfGilt = millis() - frageSeit > leseZeit;
      strlcpy(knopfNr, karte.nr, sizeof(knopfNr));
    }, LV_EVENT_PRESSED, nullptr);
    lv_obj_add_event_cb(knopf[i], [](lv_event_t *e) {
      if (knopfGilt && strcmp(knopfNr, karte.nr) == 0) antwortWaehlen((int)(intptr_t)lv_event_get_user_data(e));
    }, LV_EVENT_CLICKED, (void *)(intptr_t)i);
  }
  terminalKnopf = feldBauen(in, 12, 412, 456, 56, 16);
  lv_obj_set_style_bg_color(terminalKnopf, gemischt(BLAU, 45), 0);
  rahmenSetzen(terminalKnopf, RUHE, gemischt(BLAU, 150));
  lv_obj_center(textBauen(terminalKnopf, &schrift_mittel, 0xBED0FF, "Open terminal"));
  lv_obj_add_event_cb(terminalKnopf, [](lv_event_t *) {
    if (verbunden) Serial.printf("JUMP %s\n", karte.kennung);
  }, LV_EVENT_CLICKED, nullptr);
}

// ---- Rahmen um alles

static lv_obj_t *seiteBauen(lv_obj_t *schirm) {
  lv_obj_t *s = lv_obj_create(schirm);
  lv_obj_set_size(s, BREITE, HOEHE);
  lv_obj_set_style_bg_opa(s, LV_OPA_TRANSP, 0);
  lv_obj_set_style_border_width(s, 0, 0);
  lv_obj_set_style_radius(s, 0, 0);
  lv_obj_set_style_pad_all(s, 0, 0);
  lv_obj_remove_flag(s, LV_OBJ_FLAG_SCROLLABLE);
  return s;
}

static void oberflaecheBauen() {
  lv_obj_t *schirm = lv_screen_active();
  lv_obj_set_style_bg_color(schirm, lv_color_hex(SCHWARZ), 0);
  lv_obj_remove_flag(schirm, LV_OBJ_FLAG_SCROLLABLE);

  lv_style_init(&flaeche);
  lv_style_set_bg_color(&flaeche, lv_color_hex(FLAECHE));
  lv_style_set_bg_opa(&flaeche, LV_OPA_COVER);
  lv_style_set_border_color(&flaeche, lv_color_hex(RAND));
  lv_style_set_border_width(&flaeche, 1);
  lv_style_set_pad_all(&flaeche, 0);
  lv_style_init(&gedruecktStil);
  lv_style_set_bg_color(&gedruecktStil, lv_color_hex(0x2B2F3B));

  for (int i = 1; i <= 3; i++) seiten[i] = seiteBauen(schirm);
  sitzungenBauen(seiten[SITZUNGEN]);
  tastenBauen(seiten[TASTEN]);
  frageBauen(seiten[FRAGE]);
  for (auto &p : punkte) p = balkenBauen(schirm, 0, 0, 6, 6, lv_color_hex(HELL));
  lv_obj_add_event_cb(schirm, beiWischen, LV_EVENT_GESTURE, nullptr);
  seiteZeigen(SITZUNGEN);

  hinweis = textBauen(lv_layer_top(), &schrift_mittel, HELL, "Waiting for your Mac");
  lv_obj_set_style_bg_color(hinweis, lv_color_hex(0x232733), 0);
  lv_obj_set_style_bg_opa(hinweis, LV_OPA_COVER, 0);
  lv_obj_set_style_pad_hor(hinweis, 24, 0);
  lv_obj_set_style_pad_ver(hinweis, 14, 0);
  lv_obj_set_style_radius(hinweis, 18, 0);
  lv_obj_align(hinweis, LV_ALIGN_CENTER, 0, 0);
}

static void verbundenSetzen(bool neu) {
  verbunden = neu;
  for (int i = 1; i <= 3; i++) lv_obj_set_style_opa(seiten[i], neu ? LV_OPA_COVER : LV_OPA_40, 0);
  sichtbar(hinweis, !neu);
}

static void zeitSetzen(char *text) {  // "12:31|Mittwoch|23. Dezember"
  char *tag = strchr(text, '|');
  char *dat = tag ? strchr(tag + 1, '|') : nullptr;
  if (!dat) return;
  *tag++ = 0;
  *dat++ = 0;
  char zeile[64];
  snprintf(zeile, sizeof(zeile), "%s, %s", tag, dat);
  textWennNeu(uhr, text);
  textWennNeu(tagZeile, zeile);
}

static void zustaendePflegen() {
  const uint32_t jetzt = millis();
  const bool da = letzteZeileVomMac != 0 && jetzt - letzteZeileVomMac < VERBUNDEN_FRIST_MS;
  if (da != verbunden) verbundenSetzen(da);
  for (int i = 0; i < ANZAHL; i++) {
    uint32_t alter = jetzt - kacheln[i].seit;
    if (kacheln[i].zustand == WARTET && alter > ANTWORT_FRIST_MS) zustandSetzen(i, SCHLECHT);
    else if (kacheln[i].zustand == GUT && alter > 700) zustandSetzen(i, RUHE);
    else if (kacheln[i].zustand == SCHLECHT && alter > 1800) zustandSetzen(i, RUHE);
    alter = jetzt - tasten[i].seit;
    if (tasten[i].rueckmeldung == WARTET && alter > 8000) tastenRahmen(i, SCHLECHT);
    else if (tasten[i].rueckmeldung == GUT && alter > 700) tastenRahmen(i, RUHE);
    else if (tasten[i].rueckmeldung == SCHLECHT && alter > 1800) tastenRahmen(i, RUHE);
  }
  if (antwortStand == WARTET && jetzt - antwortSeit > 11000) antwortSetzen(SCHLECHT);
  else if (antwortStand == SCHLECHT && jetzt - antwortSeit > 2500) {
    antwortSetzen(RUHE);
    frageNachziehen();
  }
  if (leseZeit > 700 && jetzt - frageSeit > leseZeit) {
    leseZeit = 700;
    if (antwortStand == RUHE) antwortSetzen(RUHE);
  }
  if (terminalSeit && jetzt - terminalSeit > 1500) {
    terminalSeit = 0;
    rahmenSetzen(terminalKnopf, RUHE, gemischt(BLAU, 150));
  }
}

// ---- Verbindung zum Mac

// Schickt ein Bild gepackt: je Gruppe gleicher Punkte ein Byte Anzahl und zwei Bytes Farbe.
static void bildSenden(const uint16_t *bild) {
  if (!bild) {
    Serial.println("PHOTO FAIL");
    return;
  }
  Serial.printf("PHOTO %u %u\n", BREITE, HOEHE);
  static uint8_t paket[768];
  size_t voll = 0;
  for (int i = 0; i < BREITE * HOEHE;) {
    int n = 1;
    while (n < 255 && i + n < BREITE * HOEHE && bild[i + n] == bild[i]) n++;
    paket[voll++] = n;
    paket[voll++] = bild[i] & 0xFF;
    paket[voll++] = bild[i] >> 8;
    if (voll == sizeof(paket)) {
      Serial.write(paket, voll);
      voll = 0;
    }
    i += n;
  }
  Serial.write(paket, voll);
  Serial.print("\nPHOTO END\n");
}

static void fotoSenden() {
  lv_draw_buf_t *bild = lv_draw_buf_create(BREITE, HOEHE, LV_COLOR_FORMAT_RGB565, BREITE * 2);
  if (bild && lv_snapshot_take_to_draw_buf(lv_screen_active(), LV_COLOR_FORMAT_RGB565, bild) == LV_RESULT_OK)
    bildSenden((const uint16_t *)bild->data);
  else
    bildSenden(nullptr);
  if (bild) lv_draw_buf_destroy(bild);
}

// "= 3-7": diese Plaetze der letzten Liste stehen unveraendert hier.
static void plaetzeUebernehmen(int von, int bis) {
  for (int i = von; i >= 0 && i <= bis && i < anzahlBasis && anzahlNeue < MAX_SITZUNGEN; i++) {
    neue[anzahlNeue++] = basis[i];
    for (int f = 0; f < anzahlBasisFragen && anzahlNeueFragen < MAX_FRAGEN; f++)
      if (strcmp(basisFragen[f].kennung, basis[i].kennung) == 0) neueFragen[anzahlNeueFragen++] = basisFragen[f];
  }
}

// Pruefsumme je Sitzung (samt Frage) und daraus ueber die ganze Liste, haengt von der Reihenfolge ab.
// Gleiche Rechnung wie checksum() in link.py.
static uint16_t sumOn(uint16_t summe, const char *zeile) {
  for (const char *c = zeile; *c; c++) summe = summe * 31 + (uint8_t)*c;
  return summe;
}

static uint16_t neueGesamtsumme() {
  uint16_t summe = 0;
  for (int i = 0; i < anzahlNeue; i++) summe = summe * 31 + neue[i].summe + 1;
  return summe;
}

// All keys of the open pages. Same calculation as checksum() in link.py.
static uint16_t tastenSumme() {
  uint16_t summe = 0;
  for (int i = 0; i < seitenAnzahl * ANZAHL; i++) summe = summe * 31 + belegung[i].summe + 1;
  return summe;
}

static void zeileVerarbeiten(char *zeile) {
  static bool teilGilt = true;  // passt die letzte Liste zu dem TEIL, der gerade kommt?
  static bool frageGilt = false;  // gehoert die naechste "A"-Zeile zu einer angenommenen Frage?
  int n = 0, bis = 0;
  uint16_t zeilenSumme = 0;
  if (zeile[0] == 'S' && zeile[1] == ' ') zeilenSumme = sumOn(0, zeile);
  else if (strchr("QA", zeile[0]) && zeile[1] == ' ' && anzahlNeue)
    neue[anzahlNeue - 1].summe = sumOn(neue[anzahlNeue - 1].summe, zeile);
  if (zeile[0] == 'K' && zeile[1] == ' ') {
    tasteBelegen(zeile + 2, sumOn(0, zeile));
  } else if (strncmp(zeile, "KEND ", 5) == 0) {
    n = zeile[5] - '0';
    if (n < 1 || n > MAX_PAGES || zeile[6]) return;  // damaged, the checksum in PONG shows it
    belegungFertig(n);
    Serial.println("DONE KEYS");
  } else if (zeile[0] == 'I' && zeile[1] == ' ') {
    iconStueck(zeile + 2);
  } else if (strncmp(zeile, "IEND ", 5) == 0) {
    iconFertig(zeile + 5);
    Serial.printf("DONE %s\n", zeile + 5);
  } else if (strcmp(zeile, "PING") == 0) {
    letzteZeileVomMac = millis();
    Serial.printf("PONG NODDECK 1 KEYS %u PAGE %d\n", tastenSumme(), offenerPlatz());
  } else if (sscanf(zeile, "OK %d", &n) == 1 && n >= 1 && n <= MAX_KEYS) {
    if ((n - 1) / ANZAHL == tastenSeite) zustandSetzen((n - 1) % ANZAHL, GUT);
  } else if (sscanf(zeile, "FAIL %d", &n) == 1 && n >= 1 && n <= MAX_KEYS) {
    if ((n - 1) / ANZAHL == tastenSeite) zustandSetzen((n - 1) % ANZAHL, SCHLECHT);
  } else if (sscanf(zeile, "TAP %d", &n) == 1 && n >= 1 && n <= ANZAHL) {
    tasteAusloesen(n - 1);
  } else if (strcmp(zeile, "LIST") == 0) {
    anzahlNeue = anzahlNeueFragen = 0;
    neueListe = frageGilt = false;  // erst mit ENDE gilt sie
    teilGilt = true;
  } else if (sscanf(zeile, "PART %d", &n) == 1) {
    anzahlNeue = anzahlNeueFragen = 0;
    neueListe = frageGilt = false;
    teilGilt = n == basisSumme;
  } else if (sscanf(zeile, "= %d-%d", &n, &bis) == 2) {
    frageGilt = false;
    plaetzeUebernehmen(n, bis);
  } else if (strncmp(zeile, "TIME ", 5) == 0) {
    zeitSetzen(zeile + 5);
  } else if (strncmp(zeile, "LIMIT", 5) == 0) {
    limitsSetzen(zeile + 5);
  } else if (zeile[0] == 'S' && zeile[1] == ' ' && strlen(zeile) > 13 && zeile[10] == ' ' && zeile[13] == '\t') {
    char *zeit = zeile + 14;
    char *name = strchr(zeit, '\t');
    if (name && anzahlNeue < MAX_SITZUNGEN) {
      *name++ = 0;
      Sitzung &s = neue[anzahlNeue++];
      strlcpy(s.kennung, zeile + 2, sizeof(s.kennung));
      s.zustand = zeile[11];
      s.farbe = zeile[12] >= '1' && zeile[12] < '1' + ANZAHL_FARBEN ? zeile[12] - '0' : 0;
      s.summe = zeilenSumme;
      strlcpy(s.zeit, zeit, sizeof(s.zeit));
      strlcpy(s.name, name, sizeof(s.name));
    }
  } else if (zeile[0] == 'Q' && zeile[1] == ' ' && strlen(zeile) > 21 && zeile[10] == ' ' && zeile[19] == ' ' && zeile[21] == '\t') {
    char *titel = zeile + 22;
    char *text = strchr(titel, '\t');
    char *hin = text ? strchr(text + 1, '\t') : nullptr;
    frageGilt = hin && anzahlNeueFragen < MAX_FRAGEN;
    if (hin && anzahlNeueFragen < MAX_FRAGEN) {
      *text++ = 0;
      *hin++ = 0;
      for (char *c = text; *c; c++)
        if (*c == 30) *c = '\n';
      Frage &f = neueFragen[anzahlNeueFragen++];
      strlcpy(f.kennung, zeile + 2, sizeof(f.kennung));
      strlcpy(f.nr, zeile + 11, sizeof(f.nr));
      f.art = zeile[20];
      f.anzahl = 0;
      strlcpy(f.titel, titel, sizeof(f.titel));
      strlcpy(f.hinweis, hin, sizeof(f.hinweis));
      // Nie einen gekuerzten Text mit Knoepfen anbieten
      if (strlcpy(f.text, text, sizeof(f.text)) >= sizeof(f.text)) f.art = 'm';
    }
  } else if (zeile[0] == 'A' && zeile[1] == ' ' && strlen(zeile) > 4 && zeile[3] == '\t') {
    if (frageGilt && neueFragen[anzahlNeueFragen - 1].anzahl < 4) {
      Frage &f = neueFragen[anzahlNeueFragen - 1];
      f.wahl[f.anzahl].k = zeile[2];
      strlcpy(f.wahl[f.anzahl++].text, zeile + 4, sizeof(f.wahl[0].text));
    }
  } else if (sscanf(zeile, "END %d", &n) == 1) {
    const uint16_t summe = neueGesamtsumme();
    if (teilGilt && n == summe) {
      neueListe = neueListeDa = true;
      memcpy(basis, neue, sizeof(basis));
      memcpy(basisFragen, neueFragen, sizeof(Frage) * MAX_FRAGEN);
      anzahlBasis = anzahlNeue;
      anzahlBasisFragen = anzahlNeueFragen;
      basisSumme = summe;
      neueSumme = summe;
    } else {
      Serial.println("RESEND");
    }
  } else if (strcmp(zeile, "NOLIST") == 0) {
    anzahlNeue = anzahlNeueFragen = anzahlBasis = anzahlBasisFragen = 0;
    neueListe = true;
    neueListeDa = false;
    basisSumme = -1;
  } else if (strncmp(zeile, "JOK ", 4) == 0) {
    sprungAntwort(zeile + 4, GUT);
  } else if (strncmp(zeile, "JFAIL ", 6) == 0) {
    sprungAntwort(zeile + 6, SCHLECHT);
  } else if (strncmp(zeile, "AOK ", 4) == 0) {
    antwortQuittung(zeile + 4, true);
  } else if (strncmp(zeile, "AFAIL ", 6) == 0) {
    antwortQuittung(zeile + 6, false);
  } else if (sscanf(zeile, "SESSION %d", &n) == 1 && n >= 1 && n <= ANZAHL) {
    if (offeneSeite == SITZUNGEN) sitzungAusloesen(n - 1);
  } else if (sscanf(zeile, "CHOICE %d", &n) == 1 && n >= 1 && n <= 4) {
    if (offeneSeite == FRAGE) antwortWaehlen(n - 1);
  } else if (sscanf(zeile, "GROUP %d", &n) == 1 && n >= 0 && n * ANZAHL < anzahlSitzungen && n != gruppe) {
    uebergang(n > gruppe ? LV_DIR_TOP : LV_DIR_BOTTOM, gruppeZeigen, n);
  } else if (sscanf(zeile, "PAGE %d", &n) == 1) {
    blaettern(n);
  } else if (sscanf(zeile, "LIGHT %d", &n) == 1 && (n == 0 || n == 1)) {
    if (n) lichtSetzen(true);
    else ausschalten();
  } else if (strcmp(zeile, "GLASS") == 0) {
    bildSenden(gfx->getFramebuffer());  // wie es wirklich auf dem Glas liegt, also gedreht
  } else if (strcmp(zeile, "PHOTO") == 0) {
    fotoSenden();
  } else if (strcmp(zeile, "INFO") == 0) {
    lv_obj_invalidate(lv_screen_active());
    const uint32_t start = millis();
    kopierZeit = 0;
    lv_refr_now(nullptr);
    Serial.printf("INFO full frame in %u ms, copying %u ms of it, last swipe %u frames in %u ms\n", (unsigned)(millis() - start),
                  (unsigned)(kopierZeit / 1000), (unsigned)schiebeBilder, (unsigned)schiebeZeit);
    Serial.printf("INFO touch=0x%02X touches=%u last=%d,%d connected=%d light=%d uptime=%us heap=%u psram=%u\n",
                  touchAdresse, (unsigned)beruehrungen, letztesX, letztesY, verbunden, !dunkel,
                  (unsigned)(millis() / 1000), (unsigned)ESP.getFreeHeap(), (unsigned)ESP.getFreePsram());
  }
}

static void seriellLesen() {
  static char puffer[1600];  // eine Frage mit langem Befehl ist eine Zeile
  static size_t laenge = 0;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      puffer[laenge] = 0;
      if (laenge) zeileVerarbeiten(puffer);
      laenge = 0;
    } else if (laenge < sizeof(puffer) - 1) {
      puffer[laenge++] = c;
    }
  }
}

void setup() {
  Serial.setRxBufferSize(8192);  // eine ganze Sitzungsliste passt hinein
  Serial.begin(115200);
  pinMode(LICHT_PIN, OUTPUT);
  digitalWrite(LICHT_PIN, LOW);
  LittleFS.begin(true);  // formats itself on the very first start

  // Auf Kern 0 starten: die staendige Bildausgabe laeuft dann dort und bremst das Zeichnen
  // (Kern 1) nicht.
  static volatile int bildOk = -1;
  xTaskCreatePinnedToCore([](void *) {
    bildOk = gfx->begin();
    vTaskDelete(nullptr);
  }, "bild", 8192, nullptr, 5, nullptr, 0);
  while (bildOk < 0) delay(1);
  gfx->fillScreen(RGB565_BLACK);
  Wire.begin(TOUCH_SDA, TOUCH_SCL, 400000);
  touchSuchen();

  lv_init();
  lv_tick_set_cb([]() -> uint32_t { return millis(); });
  lv_display_t *d = lv_display_create(BREITE, HOEHE);
  const size_t groesse = BREITE * 60 * sizeof(uint16_t);
  void *puffer = heap_caps_malloc(groesse, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
  if (!puffer) puffer = heap_caps_malloc(groesse, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  lv_display_set_buffers(d, puffer, nullptr, groesse, LV_DISPLAY_RENDER_MODE_PARTIAL);
  lv_display_set_flush_cb(d, lvglFlush);
  lv_display_add_event_cb(d, [](lv_event_t *) {
    if (gezeigteSumme < 0) return;
    Serial.printf("SHOWN %d\n", (int)gezeigteSumme);
    gezeigteSumme = -1;
  }, LV_EVENT_REFR_READY, nullptr);
  lv_indev_t *finger = lv_indev_create();
  lv_indev_set_type(finger, LV_INDEV_TYPE_POINTER);
  lv_indev_set_read_cb(finger, lvglTouch);

  belegung = (Belegung *)heap_caps_calloc(MAX_KEYS, sizeof(Belegung), MALLOC_CAP_SPIRAM);
  for (int n = 0; n < MAX_KEYS; n++) strcpy(belegung[n].icon, "-");
  fragen = (Frage *)heap_caps_calloc(MAX_FRAGEN, sizeof(Frage), MALLOC_CAP_SPIRAM);
  basisFragen = (Frage *)heap_caps_calloc(MAX_FRAGEN, sizeof(Frage), MALLOC_CAP_SPIRAM);
  neueFragen = (Frage *)heap_caps_calloc(MAX_FRAGEN, sizeof(Frage), MALLOC_CAP_SPIRAM);
  oberflaecheBauen();
  verbundenSetzen(false);
  lv_refr_now(d);
  lichtSetzen(true);  // erst jetzt, damit kein Startflackern zu sehen ist
  Serial.printf("DECK READY panel=%d touch=0x%02X\n", bildOk, touchAdresse);
}

void loop() {
  seriellLesen();
  touchPflegen();
  if (lv_indev_get_state(lv_indev_get_next(nullptr)) == LV_INDEV_STATE_PRESSED) letzteBeruehrung = millis();
  zustaendePflegen();
  listeAnzeigen();
  lv_timer_handler();
  delay(4);
}
