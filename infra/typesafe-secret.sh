#!/usr/bin/env bash
# Store the TypeSafe API key (for the Jev tool router) in Secret Manager and let the API read it. Run once
# from the repo root:  bash infra/typesafe-secret.sh   then redeploy (push to main).
# The key comes from the TypeSafe console. It's typed in, never saved to a file.
set -euo pipefail

PROJECT="$(gcloud config get-value project 2>/dev/null)"
read -r -s -p "TypeSafe API key (hidden): " KEY; echo

store() {  # store NAME VALUE: create the secret, or add a new version if it exists
  if gcloud secrets describe "$1" >/dev/null 2>&1; then
    printf '%s' "$2" | gcloud secrets versions add "$1" --data-file=- >/dev/null && echo "  $1: new version"
  else
    printf '%s' "$2" | gcloud secrets create "$1" --data-file=- --replication-policy=automatic >/dev/null && echo "  $1: created"
  fi
  gcloud secrets add-iam-policy-binding "$1" --quiet --role=roles/secretmanager.secretAccessor \
    --member="serviceAccount:foxhood-api@$PROJECT.iam.gserviceaccount.com" >/dev/null
}

store typesafe-api-key "$KEY"
unset KEY
echo "Done. Push to main (or run infra/deploy.sh) so the API picks it up."
