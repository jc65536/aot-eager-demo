#!/bin/sh
# Starts the API. APP_JAR, set by the image, is the extracted jar. AOT_MODE selects how the JVM uses the AOT cache:
#   auto   (default) use /app/aot/app.aot if the image contains one
#   off    ignore the AOT cache, even if the image contains one (no rebuild or retrain needed to toggle)
#   record training run: record loaded classes and method profiles to /aot/app.aotconf on exit
#   create build /aot/app.aot from /aot/app.aotconf, then exit
#
# When serving (auto and off):
#   JAVA_EXTRA_OPTS is appended to JAVA_OPTS, e.g. to try JIT flags without a rebuild.
#   API_EAGER_CLASSES=true also logs class loading to /tmp/class-load.log, which the API reads at
#   startup to initialize the classes loaded from the AOT cache (see EagerClassInit).
#
# The JVM only accepts a cache whose classpath jars have the same size and modification time as at
# training, so every build needs a new cache. The create step stamps those attributes, and auto mode
# refuses a cache whose stamp doesn't match, with a clear warning instead of the JVM's silent fallback.
set -e
APP="${APP_JAR:?APP_JAR must name the API jar}"

# A cache also belongs to one exact JVM build, which the floating base-image tag can change.
jar_stamp() {
  grep JAVA_RUNTIME_VERSION "$JAVA_HOME/release"
  stat -c '%n %s %Y' application/*.jar application/lib/*.jar
}

if [ "${API_EAGER_CLASSES:-false}" = true ]; then
  JAVA_EXTRA_OPTS="$JAVA_EXTRA_OPTS -Xlog:class+load=info:file=/tmp/class-load.log::filecount=0"
fi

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
        exec java $JAVA_OPTS $JAVA_EXTRA_OPTS -XX:AOTCache=/app/aot/app.aot \
          -XX:+UnlockExperimentalVMOptions -XX:+AOTCompileEagerly -jar "$APP"
      fi
      echo "WARNING: the AOT cache was trained on a different build of the jars or JVM; starting" \
        "without it (no JIT warmup). Run scripts/start.sh (or scripts/train.sh) to retrain." >&2
    fi
    exec java $JAVA_OPTS $JAVA_EXTRA_OPTS -jar "$APP"
    ;;
  off)
    echo "AOT cache disabled (AOT_MODE=off)" >&2
    exec java $JAVA_OPTS $JAVA_EXTRA_OPTS -jar "$APP"
    ;;
  *)
    echo "Unknown AOT_MODE: $AOT_MODE" >&2
    exit 2
    ;;
esac
