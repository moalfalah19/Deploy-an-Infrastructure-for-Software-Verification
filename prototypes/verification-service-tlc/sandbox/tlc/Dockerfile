# Sandbox image for TLC jobs: Java plus the TLA+ tools, nothing else.
# Build with scripts/build_sandbox.sh (it runs from the repo root).
FROM eclipse-temurin:21-jre-alpine

# TLC, the Community Modules and the TLAPS proof library (see scripts/download_tlc.sh).
COPY tools/tla2tools.jar tools/CommunityModules-deps.jar /opt/tlc/
COPY tools/tlaps/ /opt/tlc/tlaps/

# Jobs run as this non-root user (DockerSandbox passes --user 10001:10001).
RUN adduser -D -H -u 10001 verifier
USER 10001
WORKDIR /spec
