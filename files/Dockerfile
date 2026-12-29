# Development image for Hike: run, test, lint and package the
# application with Debian testing packages only.
#
# The source tree is not copied into the image: tools/docker.sh mounts the
# repository at /src. Rebuild the image only when this package list changes.

FROM debian:testing-backports

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        # Runtime
        python3 \
        python3-pyqt6 \
        python3-pyqt5 \
        python3-requests \
        python3-networkx \
        python3-gpxpy \
        python3-numpy \
        # Display: Wayland plugins, X11 cursor library needed by Qt >= 6.5
        qt6-wayland \
        qtwayland5 \
        libxcb-cursor0 \
        # SVG support for the application icon and the point symbols
        qt6-svg-plugins \
        libqt5svg5 \
        fonts-dejavu-core \
        ca-certificates \
        # Tests and static analysis
        python3-pytest \
        python3-pytestqt \
        ruff \
        # Translations
        pyqt6-dev-tools \
        qt6-l10n-tools \
        # Debian packaging, and lintian to check the package;
        # dpkg-buildpackage always requires build-essential
        build-essential \
        debhelper \
        dh-python \
        pybuild-plugin-pyproject \
        python3-all \
        python3-setuptools \
        dpkg-dev \
        fakeroot \
        lintian \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
