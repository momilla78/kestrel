#!/usr/bin/env bash
# Creates the Terraform remote-state backend for infra/terraform, once: Terraform cannot
# create the bucket that holds its own state. Then writes backend.hcl for
# `terraform init -backend-config=backend.hcl` (keep it out of version control).
#
#   export AWS_PROFILE=<your profile>   # IAM Identity Center (SSO) recommended, no access keys
#   KESTREL_ACCOUNT=111122223333 infra/terraform/bootstrap-state.sh
#
# Idempotent. Cost: a few KB in S3, well under 0.01 USD a month. The lock is a file next to
# the state (use_lockfile).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

REGION="${AWS_REGION:-eu-central-1}"
EXPECTED_ACCOUNT="${KESTREL_ACCOUNT:?set KESTREL_ACCOUNT to the 12-digit account id Kestrel deploys to}"

ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
if [[ "$ACCOUNT_ID" != "$EXPECTED_ACCOUNT" ]]; then
  echo "Wrong account ($ACCOUNT_ID): KESTREL_ACCOUNT says $EXPECTED_ACCOUNT." >&2
  exit 1
fi
BUCKET="kestrel-terraform-state-${ACCOUNT_ID}"
TAGS='TagSet=[{Key=Project,Value=kestrel},{Key=ManagedBy,Value=bootstrap-script}]'

echo "State bucket s3://${BUCKET} (${REGION})..."
if aws s3api head-bucket --bucket "${BUCKET}" 2>/dev/null; then
  echo "  already exists"
else
  aws s3api create-bucket --bucket "${BUCKET}" --region "${REGION}" \
    --create-bucket-configuration LocationConstraint="${REGION}" >/dev/null
fi
aws s3api put-bucket-versioning --bucket "${BUCKET}" --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption --bucket "${BUCKET}" --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
aws s3api put-public-access-block --bucket "${BUCKET}" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-tagging --bucket "${BUCKET}" --tagging "${TAGS}"

cat > backend.hcl <<HCL
bucket         = "${BUCKET}"
key            = "infra/terraform.tfstate"
region         = "${REGION}"
use_lockfile   = true
encrypt        = true
HCL
echo "Done: backend ${BUCKET}, written to infra/terraform/backend.hcl."
