# Submit the tested artifact once, then verify this release on the live origin.
set -eu

artifact=${1:?Pass the path to the application artifact.}
release_id=$(cat "$artifact/release-id.txt")
if ! printf '%s\n' "$release_id" | grep -Eq '^[0-9a-f]{32}$'; then
    printf '%s\n' 'The application artifact is missing a valid release ID.' >&2
    exit 1
fi
python3 "$artifact/configure_cloud_firewall.py" --check
hostname=$(az webapp show --resource-group "$GENIE_RESOURCE_GROUP" --name "$GENIE_APP_NAME" --query defaultHostName --output tsv)
origin=$(az webapp config appsettings list --resource-group "$GENIE_RESOURCE_GROUP" --name "$GENIE_APP_NAME" --query "[?name=='GENIE_PUBLIC_URL'].value | [0]" --output tsv)

deploy_log=$(mktemp)
trap 'rm -f "$deploy_log"' EXIT
if az webapp deploy --resource-group "$GENIE_RESOURCE_GROUP" --name "$GENIE_APP_NAME" \
    --src-path "$artifact/data-genie.zip" --type zip --clean true --restart true \
    --async true --track-status false --only-show-errors >"$deploy_log" 2>&1; then
    cat "$deploy_log"
else
    status=$?
    cat "$deploy_log" >&2
    if ! grep -Eq 'HTTP_504|504(\.0)? Gateway[[:space:]-]*Time[[:space:]-]*out' "$deploy_log"; then
        exit "$status"
    fi
    printf '%s\n' 'Deployment submission timed out. Checking for this exact release without submitting it again.'
fi

python3 "$artifact/verify_cloud.py" "${origin:-https://$hostname}" --release-id "$release_id"
