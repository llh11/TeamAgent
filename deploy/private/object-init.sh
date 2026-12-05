#!/bin/sh
set -eu
attempt=0
until mc alias set private "$TEAMAGENT_OBJECT_ENDPOINT" "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null; do
  attempt=$((attempt + 1))
  [ "$attempt" -lt 60 ] || exit 1
  sleep 2
done
mc mb --ignore-existing "private/$TEAMAGENT_OBJECT_BUCKET"
mc admin user add private "$AWS_ACCESS_KEY_ID" "$AWS_SECRET_ACCESS_KEY"
cat > /tmp/teamagent-object-policy.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["s3:ListBucket","s3:GetBucketLocation"],"Resource":["arn:aws:s3:::$TEAMAGENT_OBJECT_BUCKET"]},{"Effect":"Allow","Action":["s3:GetObject","s3:PutObject"],"Resource":["arn:aws:s3:::$TEAMAGENT_OBJECT_BUCKET/v4/*"]}]}
EOF
mc admin policy create private teamagent-hub /tmp/teamagent-object-policy.json
mc admin policy attach private teamagent-hub --user "$AWS_ACCESS_KEY_ID"
