# scitex-courier with nothing else in it: no shell, no package manager, and no GPL parts beside our own program.
#   docker build -f containers/Dockerfile -t scitex-courier .
#   docker run --rm -v "$PWD:/data" --user "$(id -u):$(id -g)" scitex-courier --help
#   docker run --rm --entrypoint /usr/bin/python3 scitex-courier -c 'print(open("/licences.json").read())'
# The base and the Python packages are pinned. Alpine keeps only the newest build of its own packages.
ARG ALPINE=alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f
FROM ${ALPINE} AS build
RUN apk add --no-cache python3 py3-pip llvm-libunwind
COPY pyproject.toml README.md LICENSE /source/
COPY src /source/src
COPY containers/constraints.txt containers/build-tools.txt /
# --no-deps and --no-build-isolation: pip fetches what the two lists name, and nothing else.
ENV PIP_ROOT_USER_ACTION=ignore PIP_BREAK_SYSTEM_PACKAGES=1 PIP_NO_DEPS=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN pip install --only-binary :all: --target /build-tools --requirement /build-tools.txt
RUN pip install --only-binary :all: --target /app --requirement /constraints.txt
RUN PYTHONPATH=/build-tools pip install --no-index --no-build-isolation --target /app /source
COPY containers/collect.py /collect.py
RUN python3 /collect.py /out

FROM scratch
COPY --from=build /out/ /
ENV PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1
WORKDIR /data
USER 65532:65532
ENTRYPOINT ["/usr/bin/python3", "-m", "scitex_courier"]
