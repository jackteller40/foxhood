#!/usr/bin/env bash
# Store the Plaid keys in Secret Manager and let the API read them. Run once from the repo root:
#   bash infra/plaid-secrets.sh   then redeploy (push to main) to switch bank connections on (owner only).
# The keys come from https://dashboard.plaid.com/developers/keys. Use the PRODUCTION secret: on the free Trial
# plan it allows 10 real connections. They're typed in, never saved to a file.
set -euo pipefail

PROJECT="$(gcloud config get-value project 2>/dev/null)"
read -r -p "Plaid client_id: " CLIENT_ID
read -r -s -p "Plaid production secret (hidden): " SECRET; echo

store() {  # store NAME VALUE: create the secret, or add a new version if it exists
  if gcloud secrets describe "$1" >/dev/null 2>&1; then
    printf '%s' "$2" | gcloud secrets versions add "$1" --data-file=- >/dev/null && echo "  $1: new version"
  else
    printf '%s' "$2" | gcloud secrets create "$1" --data-file=- --replication-policy=automatic >/dev/null && echo "  $1: created"
  fi
  gcloud secrets add-iam-policy-binding "$1" --quiet --role=roles/secretmanager.secretAccessor \
    --member="serviceAccount:foxhood-api@$PROJECT.iam.gserviceaccount.com" >/dev/null
}

store plaid-client-id "$CLIENT_ID"
store plaid-secret "$SECRET"
unset CLIENT_ID SECRET
echo "Done. Push to main (or run infra/deploy.sh) so the API picks them up. The nightly broker-sync job syncs banks too."
