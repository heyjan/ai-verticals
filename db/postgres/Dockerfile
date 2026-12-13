# Postgres with the pg_textsearch extension (BM25 ranked full-text search,
# https://github.com/timescale/pg_textsearch). Built in a throwaway stage so
# the runtime image carries only the compiled extension files.
ARG PG_IMAGE=postgres:17-alpine

FROM ${PG_IMAGE} AS build
ARG PG_TEXTSEARCH_VERSION=v1.6.0
RUN apk add --no-cache build-base git
RUN git clone --depth 1 --branch ${PG_TEXTSEARCH_VERSION} \
      https://github.com/timescale/pg_textsearch.git /src
WORKDIR /src
# with_llvm=no: skip JIT bitcode, which would need clang/llvm in the image.
RUN make with_llvm=no -j"$(nproc)" && make with_llvm=no install DESTDIR=/out

FROM ${PG_IMAGE}
COPY --from=build /out/usr/local/ /usr/local/
