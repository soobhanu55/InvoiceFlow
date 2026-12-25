#!/usr/bin/env bash
# Creates or updates the demo on Azure and publishes the page. Needs az (signed in), terraform and node.
#   ./deploy.sh          ./deploy.sh -auto-approve
set -euo pipefail
cd "$(dirname "$0")"
sub=$(az account show --query id -o tsv)
limit=$(az rest --method get --url "https://management.azure.com/subscriptions/$sub?api-version=2022-12-01" --query "subscriptionPolicies.spendingLimit" -o tsv)
if [ "$limit" != "On" ] && [ "${ALLOW_BILLING:-no}" != "yes" ]; then
  echo "This subscription has no spending limit, so it could cost real money. Set ALLOW_BILLING=yes if you accept that."; exit 1
fi
export ARM_SUBSCRIPTION_ID=$sub
for p in Microsoft.App Microsoft.Storage Microsoft.CognitiveServices; do az provider register --namespace $p --wait & done; wait
terraform init -input=false
terraform apply "$@"
(cd ../web && npm ci --no-audit --no-fund && VITE_API_URL=$(terraform -chdir=../deploy output -raw api) npm run build)
account=$(az storage account list -g invoiceflow --query "[0].name" -o tsv)
# shellcheck disable=SC2016  # $web is the literal name of the container
upload() { az storage blob upload-batch --account-name "$account" --auth-mode key -d '$web' -s ../web/dist --overwrite --only-show-errors --no-progress -o none "$@"; }
upload --pattern 'assets/*' --content-cache-control "public, max-age=31536000, immutable"
upload --content-cache-control "public, max-age=300"
echo "Live at $(terraform output -raw site)"
