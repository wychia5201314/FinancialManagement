# Nightly database backups: pg_dump, kept locally, and an encrypted copy sent off-site.
FROM postgres:16-alpine
RUN apk add --no-cache age rclone curl ca-certificates tzdata
COPY backup-loop.sh /usr/local/bin/backup-loop.sh
ENTRYPOINT ["sh", "/usr/local/bin/backup-loop.sh"]
