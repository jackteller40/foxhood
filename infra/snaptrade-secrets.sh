#!/usr/bin/env bash
# Store the SnapTrade Commercial API keys in Secret Manager and let the API read them. Run once from the
# repo root:  bash infra/snaptrade-secrets.sh   then redeploy (push to main) to switch brokerages on.
# The keys come from https://dashboard.snaptrade.com (API key page). They're typed in, never saved to a file.
set -euo pipefail

PROJECT="$(gcloud config get-value project 2>/dev/null)"
read -r -p "SnapTrade clientId: " CLIENT_ID
read -r -s -p "SnapTrade consumerKey (hidden): " CONSUMER_KEY; echo

store() {  # store NAME VALUE: create the secret, or add a new version if it exists
  if gcloud secrets describe "$1" >/dev/null 2>&1; then
    printf '%s' "$2" | gcloud secrets versions add "$1" --data-file=- >/dev/null && echo "  $1: new version"
  else
    printf '%s' "$2" | gcloud secrets create "$1" --data-file=- --replication-policy=automatic >/dev/null && echo "  $1: created"
  fi
  gcloud secrets add-iam-policy-binding "$1" --quiet --role=roles/secretmanager.secretAccessor \
    --member="serviceAccount:foxhood-api@$PROJECT.iam.gserviceaccount.com" >/dev/null
}

store snaptrade-client-id "$CLIENT_ID"
store snaptrade-consumer-key "$CONSUMER_KEY"
unset CLIENT_ID CONSUMER_KEY
echo "Done. Push to main (or run infra/deploy.sh) so the API picks them up, then run infra/scheduler.sh for the nightly sync."
