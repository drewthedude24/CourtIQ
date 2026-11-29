#!/bin/bash
# Run on the EC2 server (as root) to swap in the newest image from ECR.
# Videos stay in /srv/courtiq/storage and data stays in RDS, so nothing is lost.
set -euo pipefail

REGION=us-east-2
REGISTRY=$(aws sts get-caller-identity --query Account --output text).dkr.ecr.$REGION.amazonaws.com
DATABASE_URL=$(docker inspect courtiq --format '{{range .Config.Env}}{{println .}}{{end}}' | grep ^DATABASE_URL=)

aws ecr get-login-password --region $REGION | docker login --username AWS --password-stdin $REGISTRY
docker pull $REGISTRY/courtiq:latest
docker rm -f courtiq
# The app only listens on the server itself (127.0.0.1). Caddy is the only way in from outside.
# FORWARDED_ALLOW_IPS lets the app trust Caddy's "this visit came in over https" header.
docker run -d --name courtiq --restart unless-stopped -p 127.0.0.1:8000:8000 \
  -e "$DATABASE_URL" -e FORWARDED_ALLOW_IPS='*' \
  -v /srv/courtiq/storage:/app/storage \
  $REGISTRY/courtiq:latest

# Caddy answers on ports 80 and 443, gets a free https certificate from Let's Encrypt, renews
# it by itself and passes every visit on to the app. The certificate is kept in /srv/caddy,
# so a redeploy reuses it instead of asking for a new one.
docker rm -f caddy 2>/dev/null || true
docker run -d --name caddy --restart unless-stopped --network host \
  -v /srv/caddy:/data \
  caddy:2.10 caddy reverse-proxy --from courtiq.andrewmeng.dev --to localhost:8000
docker image prune -f
