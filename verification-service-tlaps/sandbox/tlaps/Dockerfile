# Sandbox image for TLAPS jobs: the proof manager tlapm with its provers
# (Zenon, Z3, Isabelle, LS4). Build with scripts/build_sandbox.sh.
#
# TLAPS is only built for Linux on x86-64, so the image is always x86-64. On an
# Apple Silicon Mac, Docker runs it through emulation, which is slower.
# Ubuntu 26.04 because the tlapm build needs glibc 2.42 or newer.
FROM --platform=linux/amd64 ubuntu:26.04

COPY tools/tlapm/ /opt/tlapm/

# Jobs run as this non-root user (DockerSandbox passes --user 10001:10001).
RUN useradd --no-create-home --uid 10001 verifier
USER 10001
WORKDIR /spec
