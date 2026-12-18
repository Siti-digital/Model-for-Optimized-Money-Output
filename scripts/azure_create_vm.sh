#!/usr/bin/env bash
# Create the Momo engine VM from Azure Cloud Shell (portal → >_ → Bash). Paste and run; takes 2-4 minutes.
# Picks the first region your subscription allows (Azure for Students restricts regions) that has a 2 vCPU / 4+ GiB
# size, then creates Ubuntu 24.04 with ports 22, 80 and 443 open. Two SSH keys are allowed: the engine machine's
# deploy key (below) and a key kept in your Cloud Shell (~/.ssh/id_rsa), so you can always log in yourself too.
set -euo pipefail
RG=momo-rg
VM=momo-vm
DEPLOY_KEY='ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJm85Y7zL1C9jAD0cS6oliRZHouTDrFMLkkBAIHYPl2j momo-engine-deploy'
PREFERRED="centralindia southindia westindia southeastasia eastasia uaenorth koreacentral japaneast northeurope westeurope uksouth eastus2 westus2 centralus"
SIZES="Standard_B2s Standard_B2as_v2 Standard_B2als_v2 Standard_B2s_v2 Standard_D2as_v5"

echo "== Regions this subscription allows"
ALLOWED=$(az policy assignment list --disable-scope-strict-match --query "[].parameters.listOfAllowedLocations.value[]" -o tsv 2>/dev/null | sort -u | tr '\n' ' ')
[ -z "$ALLOWED" ] && ALLOWED="$PREFERRED"   # no region policy: any region
echo "$ALLOWED"

LOC=""; SIZE=""
for r in $PREFERRED $ALLOWED; do
  case " $ALLOWED " in *" $r "*) ;; *) continue;; esac
  for s in $SIZES; do
    ok=$(az vm list-skus --location "$r" --size "$s" --resource-type virtualMachines \
         --query "[?name=='$s' && length(restrictions)==\`0\`].name | [0]" -o tsv 2>/dev/null || true)
    if [ "$ok" = "$s" ]; then LOC=$r; SIZE=$s; break 2; fi
  done
  echo "   $r: no suitable size available, trying the next region"
done
[ -z "$LOC" ] && { echo "No allowed region has a 2 vCPU / 4 GiB size available. Send this output to Claude."; exit 1; }
echo "== Using region $LOC, size $SIZE"

[ -f ~/.ssh/id_rsa.pub ] || ssh-keygen -q -t rsa -b 4096 -N "" -f ~/.ssh/id_rsa
printf '%s\n%s\n' "$DEPLOY_KEY" "$(cat ~/.ssh/id_rsa.pub)" > /tmp/momo_keys.pub

az group create -n "$RG" -l "$LOC" -o none
az vm create -g "$RG" -n "$VM" -l "$LOC" --size "$SIZE" \
  --image Canonical:ubuntu-24_04-lts:server:latest \
  --admin-username azureuser --ssh-key-values /tmp/momo_keys.pub \
  --public-ip-sku Standard --public-ip-address-allocation static \
  --storage-sku StandardSSD_LRS --os-disk-size-gb 64 \
  --nsg-rule SSH -o none
az vm open-port -g "$RG" -n "$VM" --port 80,443 --priority 1010 -o none

IP=$(az vm show -d -g "$RG" -n "$VM" --query publicIps -o tsv)
echo
echo "================================================================"
echo " DONE. Send this line to Claude:   MOMO_VM $IP $LOC $SIZE"
echo "================================================================"
