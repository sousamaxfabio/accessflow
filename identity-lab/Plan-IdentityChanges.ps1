[CmdletBinding()]
param(
    [string] $InputPath = (Join-Path $PSScriptRoot 'demo-requests.json')
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Fictional group names stand in for tenant-specific group object IDs.
$roleGroups = @{
    support = @('m365-staff', 'teams-support')
    finance = @('m365-staff', 'teams-finance', 'sharepoint-finance-restricted')
}
$managedGroups = @('m365-staff', 'teams-support', 'teams-finance', 'sharepoint-finance-restricted')
$restrictedGroups = @('sharepoint-finance-restricted')

$requests = Get-Content -LiteralPath $InputPath -Raw | ConvertFrom-Json -AsHashtable -NoEnumerate
if ($requests -isnot [array] -or $requests.Count -eq 0) {
    throw 'Input must be a non-empty JSON array of requests.'
}

$seenRequestIds = @{}
$plans = @(
    foreach ($request in $requests) {
        if ($request -isnot [System.Collections.IDictionary]) {
            throw 'Each request must be a JSON object.'
        }
        $requestId = $request['request_id']
        $employeeId = $request['employee_id']
        $lifecycle = $request['lifecycle']
        $accountState = $request['account_state']
        $currentGroups = $request['current_groups']
        $targetRole = $request['target_role']

        if ($requestId -isnot [string] -or $requestId -notmatch '^JML-[0-9]+$' -or
            $employeeId -isnot [string] -or $employeeId -notmatch '^EMP-[0-9]+$') {
            throw 'Each request needs a valid request_id and employee_id.'
        }
        if ($seenRequestIds.ContainsKey($requestId)) {
            throw "Duplicate request ID: $requestId."
        }
        $seenRequestIds[$requestId] = $true
        if ($lifecycle -notin @('joiner', 'mover', 'leaver') -or
            $accountState -notin @('absent', 'enabled', 'disabled') -or
            $currentGroups -isnot [array]) {
            throw "Invalid lifecycle, account state, or current groups in $requestId."
        }
        foreach ($group in $currentGroups) {
            if ($group -isnot [string] -or [string]::IsNullOrWhiteSpace($group)) {
                throw "Invalid group name in $requestId."
            }
        }
        if ($accountState -eq 'absent' -and $currentGroups.Count -gt 0) {
            throw "An absent account cannot have group memberships ($requestId)."
        }
        if (($lifecycle -eq 'joiner' -and $accountState -ne 'absent') -or
            ($lifecycle -eq 'mover' -and $accountState -ne 'enabled')) {
            throw "The account state does not match the lifecycle event ($requestId)."
        }

        $desiredGroups = @()
        if ($lifecycle -eq 'leaver') {
            if ($null -ne $targetRole) {
                throw "Leaver requests cannot specify a target role ($requestId)."
            }
        }
        else {
            if ($targetRole -isnot [string] -or -not $roleGroups.ContainsKey($targetRole)) {
                throw "A supported target role is required ($requestId)."
            }
            $desiredGroups = $roleGroups[$targetRole]
        }

        $add = @($desiredGroups | Where-Object { $_ -notin $currentGroups })
        $remove = @($managedGroups | Where-Object { $_ -in $currentGroups -and $_ -notin $desiredGroups })
        $outsideScope = @($currentGroups | Where-Object { $_ -notin $managedGroups } | Sort-Object -Unique)
        $reviewReasons = @(
            if (@($add | Where-Object { $_ -in $restrictedGroups }).Count -gt 0) {
                'restricted_access_requested'
            }
            if ($lifecycle -eq 'leaver' -and $accountState -eq 'enabled') {
                'confirm_offboarding_authority'
            }
        )

        $actions = @(
            if ($lifecycle -eq 'joiner') { @{ operation = 'create_disabled_account' } }
            if ($lifecycle -eq 'leaver' -and $accountState -eq 'enabled') {
                @{ operation = 'disable_sign_in' }
            }
            foreach ($group in $remove) { @{ operation = 'remove_group'; group = $group } }
            foreach ($group in $add) { @{ operation = 'add_group'; group = $group } }
            if ($lifecycle -eq 'joiner') { @{ operation = 'enable_account' } }
        )
        $status = if ($reviewReasons.Count -gt 0) { 'review_required' }
        elseif ($actions.Count -gt 0) { 'standard_plan' }
        else { 'no_change' }

        [ordered]@{
            request_id = $requestId
            employee_id = $employeeId
            lifecycle = $lifecycle
            mode = 'dry_run'
            status = $status
            proposed_actions = $actions
            review_reasons = $reviewReasons
            memberships_outside_scope = $outsideScope
            audit = @{
                event = 'identity_plan_generated'
                policy = 'accessflow-lab-v1'
                action_count = $actions.Count
                changes_applied = $false
            }
        }
    }
)

ConvertTo-Json -InputObject $plans -Depth 6
