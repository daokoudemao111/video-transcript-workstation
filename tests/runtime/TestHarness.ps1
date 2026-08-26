Set-StrictMode -Version Latest

$script:TestFailures = 0

function Assert-True([bool]$Condition, [string]$Message) {
    if (-not $Condition) {
        throw $Message
    }
}

function Assert-Equal($Expected, $Actual, [string]$Message) {
    if ($Expected -ne $Actual) {
        throw "$Message (expected=$Expected actual=$Actual)"
    }
}

function Assert-Throws([scriptblock]$Script, [string]$MessagePattern) {
    try {
        & $Script
        throw 'Expected script to throw'
    }
    catch {
        if ($_.Exception.Message -eq 'Expected script to throw') {
            throw
        }
        if ($_.Exception.Message -notmatch $MessagePattern) {
            throw "Unexpected error: $($_.Exception.Message)"
        }
    }
}

function Invoke-TestCase([string]$Name, [scriptblock]$Script) {
    try {
        & $Script
        Write-Host "PASS $Name" -ForegroundColor Green
    }
    catch {
        $script:TestFailures += 1
        Write-Host "FAIL $Name -- $($_.Exception.Message)" -ForegroundColor Red
    }
}

function Complete-TestRun {
    if ($script:TestFailures -gt 0) {
        exit 1
    }
}
