# Local_Emulator image (Requirements 18.4, 18.5, 18.10). Build context: backend/emulator/
#
#   docker build -t watermark-emulator backend/emulator
#   docker build --build-arg PKG_ARCH=aarch64 -t watermark-emulator backend/emulator   # Arm hosts
#
# AWS Emulator publishes no prebuilt image, so this file installs the vendor Linux package. The
# package URL points at the "latest" release channel and the version is deliberately NOT pinned
# (Requirement 18.5). A failing build after a vendor change is the signal to adjust this file.
# Do not use this image for production or security testing.
#
# The emulator binds 0.0.0.0 inside the container so the container runtime can forward its port.
# Compose must publish the port on 127.0.0.1 only (Requirement 18.6). Pass the listen port and
# the auth mode on the command line, for example: -p 9297 -a off
FROM public.ecr.aws/amazonlinux/amazonlinux:2023-minimal

# Vendor package architecture: x86_64 or aarch64.
ARG PKG_ARCH=x86_64

ADD https://downloads.aws.com/aws-emulator/packages/aws-emulator/LTS/latest/aws-emulator-${PKG_ARCH}.rpm /tmp/aws-emulator.rpm
RUN rpm -i /tmp/aws-emulator.rpm \
    && rm /tmp/aws-emulator.rpm \
    && mkdir -p /home/emulator \
    && chown 1000 /home/emulator

USER 1000
ENV HOME=/home/emulator \
    EMULATOR_BIND_ADDRESS=0.0.0.0 \
    EMULATOR_TELEMETRY=off

ENTRYPOINT ["aws-emulator"]
