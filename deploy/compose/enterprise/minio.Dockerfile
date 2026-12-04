# Official upstream MinIO source is compiled by scripts/enterprise/build-minio.sh.
# No repackaged third-party binary or external image base.
FROM scratch
COPY --chown=65532:65532 minio /minio
COPY --chown=65532:65532 empty/ /data/
USER 65532:65532
VOLUME ["/data"]
EXPOSE 9000
ENTRYPOINT ["/minio"]
