FROM docker.io/library/debian:13-slim AS builder
ARG ARCH=arm64
RUN dpkg --add-architecture "$ARCH" && apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates git debhelper cmake pkg-config python3 g++ crossbuild-essential-"$ARCH" \
        libboost-dev libstdc++6:"$ARCH" libasound2-dev:"$ARCH" libavahi-client-dev:"$ARCH" \
        libexpat1-dev:"$ARCH" libflac-dev:"$ARCH" libopus-dev:"$ARCH" libpulse-dev:"$ARCH" \
        libsoxr-dev:"$ARCH" libssl-dev:"$ARCH" libvorbis-dev:"$ARCH" \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build/snapcast
ARG REVISION=f12373479243e93a97237592d6a3703539ec41d5
RUN git init && git fetch --depth 1 https://github.com/snapcast/snapcast.git "$REVISION" \
    && git checkout --detach "$REVISION" && cp -r extras/package/debian .
COPY changelog debian/changelog
COPY tolerate-stalls.patch sliding-buffer.patch /tmp/
RUN git apply /tmp/tolerate-stalls.patch && git apply /tmp/sliding-buffer.patch \
    && echo >> debian/changelog \
    && python3 debian/changelog_md2deb.py changelog.md >> debian/changelog \
    && DH_OPTIONS=-psnapclient dpkg-architecture -a"$ARCH" -c make -f debian/rules \
       CMAKEFLAGS="-DCMAKE_BUILD_TYPE=Release -DREVISION=syren2 -DBUILD_SERVER=OFF -DBUILD_WITH_PULSE=ON" binary

COPY test_timeouts.py /tmp/
RUN dpkg-deb -x ../snapclient_*_"$ARCH".deb /tmp/client \
    && if [ "$ARCH" = arm64 ] && [ "$(dpkg --print-architecture)" = amd64 ]; then \
           export SNAPCLIENT_RUNNER=qemu-aarch64; \
       fi \
    && PATH="/tmp/client/usr/bin:$PATH" python3 /tmp/test_timeouts.py

FROM scratch
COPY --from=builder /build/snapclient_*.deb /
