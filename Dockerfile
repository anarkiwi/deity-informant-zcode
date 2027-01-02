ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim-trixie AS base

FROM base AS deps
WORKDIR /src
COPY pyproject.toml .
RUN python -m venv /venv \
    && python -c "import tomllib; p = tomllib.load(open('pyproject.toml', 'rb')); \
print(*p['build-system']['requires'], *p['project']['dependencies'], *p['project']['optional-dependencies']['dev'], sep='\\n')" > /requirements.txt \
    && /venv/bin/pip install --no-cache-dir -r /requirements.txt

FROM base AS tools
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && curl -fsSL -o /etc/apt/keyrings/llvm.asc https://apt.llvm.org/llvm-snapshot.gpg.key \
    && . /etc/os-release \
    && echo "deb [signed-by=/etc/apt/keyrings/llvm.asc] https://apt.llvm.org/$VERSION_CODENAME/ llvm-toolchain-$VERSION_CODENAME-22 main" \
        > /etc/apt/sources.list.d/llvm.list \
    && apt-get update && apt-get install -y --no-install-recommends \
        clang-22 gcc libc6-dev llvm-22 libmlir-22 mlir-22-tools \
    && rm -rf /var/lib/apt/lists/*
ENV LLVM_BIN=/usr/lib/llvm-22/bin PATH="/usr/lib/llvm-22/bin:${PATH}"

FROM tools AS reader
RUN apt-get update && apt-get install -y --no-install-recommends \
        g++ libmlir-22-dev llvm-22-dev \
    && rm -rf /var/lib/apt/lists/*
COPY --from=deps /venv /venv
RUN LLVM_CONFIG=llvm-config-22 sh "$(/venv/bin/python -c 'from llvm_irbridge.reader import BUILD; print(BUILD)')" /irbridge-read

FROM deps AS build
COPY README.md LICENSE NOTICE ./
COPY deity_informant_zcode deity_informant_zcode
COPY tests tests
RUN /venv/bin/python -m build --no-isolation --outdir /dist \
    && /venv/bin/pip install --no-deps --force-reinstall /dist/*.whl \
    && /venv/bin/pip check

FROM base AS runtime
COPY --from=build /dist /dist
RUN pip install --no-cache-dir /dist/*.whl && pip check \
    && python -c "import deity_informant_zcode as z; z.ZMachine.of(5); z.assemble; z.choices"

FROM tools AS test
ENV PATH="/venv/bin:${PATH}" OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
COPY --from=build /venv /venv
COPY --from=build /dist /dist
COPY --from=runtime /etc/os-release /tmp/runtime-checked
COPY --from=reader /irbridge-read /usr/local/bin/
WORKDIR /src
COPY pyproject.toml .
COPY deity_informant_zcode deity_informant_zcode
COPY tests tests
COPY tools tools
WORKDIR /checks
COPY pyproject.toml .
COPY tests tests
CMD ["pytest", "tests/", "-n", "auto", "--dist=worksteal", "--cov=deity_informant_zcode", "--cov-fail-under=86"]
