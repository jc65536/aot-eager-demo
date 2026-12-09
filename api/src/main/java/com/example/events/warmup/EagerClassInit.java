package com.example.events.warmup;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashSet;
import java.util.Set;

/**
 * Initializes, at startup, the classes this JVM loaded from the AOT cache, in load order. The list is the
 * JVM's own {@code -Xlog:class+load} output for this run (entrypoint.sh enables it with API_EAGER_CLASSES).
 *
 * <p>Why: the AOT cache loads and links its classes when the JVM starts, but doesn't initialize them, and
 * the JVM queues a trained method's eager compile only once every class that method's training compile
 * depended on is initialized. Without this, many eager compiles wait until real traffic happens to
 * initialize their classes, and then run during that traffic. With {@code -XX:+SkipTier2IfPossible}, those
 * compiles go straight to C2.
 *
 * <p>Hidden classes (lambdas and other generated classes) are skipped: they can't be looked up by name.
 * Classes that can't be found or fail to initialize are counted and skipped.
 */
final class EagerClassInit {
    /** A class+load line for a cached class: {@code [0.012s][info][class,load] java.lang.Object source: shared objects file}. */
    private static final String MARKER = "[class,load] ";
    private static final String FROM_CACHE = " source: shared objects file";

    record Result(int listed, int initialized, int failed, long millis) {
        @Override
        public String toString() {
            return initialized + " of " + listed + " classes loaded from the AOT cache initialized (" + failed
                    + " failed) in " + millis + " ms";
        }
    }

    private EagerClassInit() {}

    static Result run(Path classLoadLog, ClassLoader loader) throws IOException {
        long start = System.nanoTime();
        Set<String> names = new LinkedHashSet<>();
        for (String line : Files.readAllLines(classLoadLog)) {
            int at = line.indexOf(MARKER);
            if (at < 0 || !line.contains(FROM_CACHE)) continue;
            String name = line.substring(at + MARKER.length(), line.indexOf(' ', at + MARKER.length()));
            if (!name.contains("/") && !name.contains("$$")) names.add(name);
        }
        int failed = 0;
        for (String name : names) {
            try {
                Class.forName(name, true, loader);
            } catch (ClassNotFoundException | LinkageError e) {
                failed++;
            }
        }
        return new Result(names.size(), names.size() - failed, failed, (System.nanoTime() - start) / 1_000_000);
    }
}
