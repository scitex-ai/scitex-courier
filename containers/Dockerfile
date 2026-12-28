# scitex-courier with nothing else in it: no shell, no package manager, and no GPL parts beside our own program.
#   docker build -f containers/Dockerfile -t scitex-courier .
#   docker run --rm -v "$PWD:/data" --user "$(id -u):$(id -g)" scitex-courier --help
#   docker run --rm --entrypoint /usr/bin/python3 scitex-courier -c 'print(open("/licences.json").read())'
ARG ALPINE=alpine:3.22
FROM ${ALPINE} AS build
RUN apk add --no-cache python3 py3-pip llvm-libunwind
COPY pyproject.toml README.md LICENSE /source/
COPY src /source/src
RUN pip install --quiet --root-user-action ignore --break-system-packages --no-compile --only-binary cryptography,cffi --target /app /source
COPY containers/collect.py /collect.py
RUN python3 /collect.py /out

FROM scratch
COPY --from=build /out/ /
ENV PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1
WORKDIR /data
USER 65532:65532
ENTRYPOINT ["/usr/bin/python3", "-m", "scitex_courier"]
