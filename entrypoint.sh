#!/bin/sh
# Starts the API. APP_JAR, set by the image, is the extracted jar. AOT_MODE selects how the JVM uses the AOT cache:
#   auto   (default) use /app/aot/app.aot if the image contains one
#   record training run: record loaded classes and method profiles to /aot/app.aotconf on exit
#   create build /aot/app.aot from /aot/app.aotconf, then exit
#
# The JVM only accepts a cache whose classpath jars have the same size and modification time as at
# training, so every build needs a new cache. The create step stamps those attributes, and auto mode
# refuses a cache whose stamp doesn't match, with a clear warning instead of the JVM's silent fallback.
set -e
APP="${APP_JAR:?APP_JAR must name the API jar}"

jar_stamp() {
  stat -c '%n %s %Y' application/*.jar application/lib/*.jar
}

case "${AOT_MODE:-auto}" in
  record)
    exec java $JAVA_OPTS -XX:AOTMode=record -XX:AOTConfiguration=/aot/app.aotconf -jar "$APP"
    ;;
  create)
    java $JAVA_OPTS -XX:AOTMode=create -XX:AOTConfiguration=/aot/app.aotconf -XX:AOTCache=/aot/app.aot -jar "$APP"
    jar_stamp > /aot/app.aot.stamp
    # Give the files to the bind mount's owner rather than root.
    chown "$(stat -c %u:%g /aot)" /aot/app.aot /aot/app.aot.stamp
    rm -f /aot/app.aotconf
    ;;
  auto)
    if [ -f /app/aot/app.aot ]; then
      if [ "$(jar_stamp)" = "$(cat /app/aot/app.aot.stamp 2>/dev/null)" ]; then
        echo "Using AOT cache /app/aot/app.aot" >&2
        exec java $JAVA_OPTS -XX:AOTCache=/app/aot/app.aot \
          -XX:+UnlockExperimentalVMOptions -XX:+AOTCompileEagerly -jar "$APP"
      fi
      echo "WARNING: the AOT cache was trained on a different build of the jars; starting" \
        "without it (no JIT warmup). Run scripts/start.sh (or scripts/train.sh) to retrain." >&2
    fi
    exec java $JAVA_OPTS -jar "$APP"
    ;;
  *)
    echo "Unknown AOT_MODE: $AOT_MODE" >&2
    exit 2
    ;;
esac
