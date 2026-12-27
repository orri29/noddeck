# Loaded by PlatformIO before the build (platformio.ini: extra_scripts).
import os

Import("env")  # noqa: F821  (provided by PlatformIO)

# LVGL ships assembler files for ARM processors (Helium, Neon). This chip is no ARM, the files would be
# empty anyway, but PlatformIO tries to build them and the build fails. So they are left out.
env.AddBuildMiddleware(lambda env, node: None, "*/lvgl/src/*.S")  # noqa: F821

# Keeps the name of your home folder out of the finished firmware.
for folder, name in ((env.subst("$PROJECT_DIR"), "firmware"),  # noqa: F821
                     (env.subst("$PROJECT_CORE_DIR"), "platformio"),  # noqa: F821
                     (os.path.expanduser("~"), "home")):
    env.Append(CCFLAGS=["-ffile-prefix-map=%s=%s" % (folder, name)])  # noqa: F821
