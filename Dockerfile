# syntax=docker/dockerfile:1
# Builds the API image: docker build --target api .
FROM gradle:9.8.1-jdk27 AS build
WORKDIR /src
COPY settings.gradle build.gradle ./
COPY api/build.gradle api/
RUN --mount=type=cache,target=/home/gradle/.gradle gradle dependencies --no-daemon -q > /dev/null
COPY api/src api/src
RUN --mount=type=cache,target=/home/gradle/.gradle gradle bootJar --no-daemon -x test
# The AOT cache can't store classes loaded from a fat jar's nested jars, so the API runs from the
# extracted layout.
RUN java -Djarmode=tools -jar api/build/libs/api-0.0.1.jar extract --destination /src/api-application

FROM eclipse-temurin:27-jre AS runtime
# curl for the compose health check.
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# Container limit is 1 GiB total; leave headroom for metaspace, threads, and direct buffers.
# Initial heap = max heap: otherwise the JVM starts at ~16 MB (1/64 of memory) and the first load
# burst after startup is spent in back-to-back collections while the heap grows.
# SerialGC explicitly: since JDK 26 (JEP 523) the JVM picks G1 even on 1 CPU / 1 GiB, where it used to
# pick Serial. On this single CPU, G1's concurrent work and costlier barriers compete with requests, and
# its young pauses ran to ~110 ms under the burst (the SLA is 35 ms); with Serial the API passes.
# The JVM sizes this heap at 616 MiB; the AOT training overlay (compose.aot-train.yaml) pins its heap
# to that size.
ENV JAVA_OPTS="-XX:+UseSerialGC -XX:MaxRAMPercentage=60 -XX:InitialRAMPercentage=60 -XX:+ExitOnOutOfMemoryError"
COPY --chmod=755 entrypoint.sh ./
ENTRYPOINT ["/app/entrypoint.sh"]

# The last layer is the AOT cache from a training run (see scripts/train.sh), if there is one,
# supplied through the "aot" build context. The cache is only valid for the exact jar layers above
# it, so it must come after them.
FROM runtime AS api
ENV APP_JAR=application/api-0.0.1.jar
COPY --from=build /src/api-application ./application
EXPOSE 8080
COPY --from=aot . ./aot/
