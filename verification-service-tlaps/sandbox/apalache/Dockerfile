# Sandbox image for Apalache jobs: Java plus Apalache (which bundles the Z3 solver).
# Build with scripts/build_sandbox.sh (it runs from the repo root).
#
# Not the Alpine image used for TLC: Z3 is a native library built for glibc.
FROM eclipse-temurin:21-jre

COPY tools/apalache/lib/apalache.jar /opt/apalache/apalache.jar

# Jobs run as this non-root user (DockerSandbox passes --user 10001:10001).
RUN useradd --no-create-home --uid 10001 verifier
USER 10001
WORKDIR /spec
