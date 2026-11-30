Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$planner = Join-Path $PSScriptRoot 'Plan-IdentityChanges.ps1'
$plans = & $planner | ConvertFrom-Json
if ($plans.Count -ne 4) { throw 'Expected four demo plans.' }
$joiner, $mover, $leaver, $unchanged = $plans

function Format-GroupActions($Plan) {
    $changes = $Plan.proposed_actions | Where-Object { $_.operation -in @('add_group', 'remove_group') }
    ($changes | ForEach-Object { "$($_.operation):$($_.group)" }) -join ','
}

if ($joiner.status -ne 'standard_plan' -or
    $joiner.proposed_actions[0].operation -ne 'create_disabled_account' -or
    $joiner.proposed_actions[-1].operation -ne 'enable_account' -or
    (Format-GroupActions $joiner) -ne 'add_group:m365-staff,add_group:teams-support') {
    throw 'Incorrect joiner plan.'
}
if ($mover.status -ne 'review_required' -or
    'restricted_access_requested' -notin $mover.review_reasons -or
    $mover.proposed_actions[0].operation -ne 'remove_group' -or
    (Format-GroupActions $mover) -ne 'remove_group:teams-support,add_group:teams-finance,add_group:sharepoint-finance-restricted' -or
    'customer-training' -notin $mover.memberships_outside_scope) {
    throw 'Incorrect mover plan.'
}
if ($leaver.status -ne 'review_required' -or
    $leaver.proposed_actions[0].operation -ne 'disable_sign_in' -or
    'confirm_offboarding_authority' -notin $leaver.review_reasons -or
    (Format-GroupActions $leaver) -ne 'remove_group:m365-staff,remove_group:teams-support' -or
    'external-partners' -notin $leaver.memberships_outside_scope) {
    throw 'Incorrect leaver plan.'
}
if ($unchanged.status -ne 'no_change' -or $unchanged.proposed_actions.Count -ne 0) {
    throw 'A matching role should produce no changes.'
}
foreach ($plan in $plans) {
    if ($plan.mode -ne 'dry_run' -or $plan.audit.changes_applied -or
        $plan.audit.action_count -ne $plan.proposed_actions.Count) {
        throw 'Unexpected execution or inconsistent audit output.'
    }
}

$invalidInput = New-TemporaryFile
try {
    '[{"request_id":"JML-005","employee_id":"EMP-105","lifecycle":"mover","account_state":"enabled","current_groups":[],"target_role":"admin"}]' |
        Set-Content -LiteralPath $invalidInput.FullName
    $rejected = $false
    try { & $planner -InputPath $invalidInput.FullName | Out-Null }
    catch {
        if ($_.Exception.Message -notlike '*supported target role*') { throw }
        $rejected = $true
    }
    if (-not $rejected) { throw 'Unsupported roles must be rejected.' }
}
finally {
    Remove-Item -LiteralPath $invalidInput.FullName
}

Write-Output 'Identity lab passed: joiner, mover, leaver, no-change, audit, and unsupported-role checks.'
