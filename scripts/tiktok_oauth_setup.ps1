<#
.SYNOPSIS
    Wizard OAuth TikTok Desktop (PKCE Hex SHA-256) untuk Windows tanpa perlu Python.
    Mengambil TIKTOK_REFRESH_TOKEN secara aman lalu menyalinnya ke Clipboard.
#>
param(
    [string]$ClientKey = "sbawbs9uo3pqylz50y",
    [string]$RedirectUri = "http://localhost:8765/callback"
)

$ErrorActionPreference = "Stop"

Write-Host "`n=== TikTok OAuth Setup (Draft / Inbox Mode) ===" -ForegroundColor Cyan
Write-Host "Client Key  : $ClientKey"
Write-Host "Redirect URI: $RedirectUri`n"

$secureSecret = Read-Host "Tempel TIKTOK_CLIENT_SECRET dari TikTok Developer Portal (input disembunyikan)" -AsSecureString
$bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureSecret)
try {
    $ClientSecret = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr).Trim()
} finally {
    [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}

if ([string]::IsNullOrWhiteSpace($ClientSecret)) {
    throw "TIKTOK_CLIENT_SECRET tidak boleh kosong."
}

# Generate PKCE code_verifier (64 char hex) & hex SHA-256 code_challenge (syarat TikTok Desktop)
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$bytes = New-Object byte[] 32
$rng.GetBytes($bytes)
$codeVerifier = ([System.BitConverter]::ToString($bytes) -replace "-", "").ToLowerInvariant()

$sha256 = [System.Security.Cryptography.SHA256]::Create()
$hashBytes = $sha256.ComputeHash([System.Text.Encoding]::ASCII.GetBytes($codeVerifier))
$codeChallenge = ([System.BitConverter]::ToString($hashBytes) -replace "-", "").ToLowerInvariant()

$stateBytes = New-Object byte[] 16
$rng.GetBytes($stateBytes)
$state = ([System.BitConverter]::ToString($stateBytes) -replace "-", "").ToLowerInvariant()

$encodedRedirect = [System.Uri]::EscapeDataString($RedirectUri)
$scope = [System.Uri]::EscapeDataString("user.info.basic,video.upload,video.publish")
$authUrl = "https://www.tiktok.com/v2/auth/authorize/?client_key=$ClientKey&scope=$scope&response_type=code&redirect_uri=$encodedRedirect&state=$state&code_challenge=$codeChallenge&code_challenge_method=S256"

# Jalankan local HTTP listener pada http://localhost:8765/
$listener = New-Object System.Net.HttpListener
$listener.Prefixes.Add("http://localhost:8765/")
$listener.Start()

Write-Host "`nMembuka halaman otorisasi TikTok di browser..." -ForegroundColor Yellow
Write-Host "Jika browser tidak terbuka otomatis, buka URL ini:"
Write-Host $authUrl -ForegroundColor DarkGray
Start-Process $authUrl

Write-Host "`nMenunggu Anda klik 'Authorize' di TikTok..." -ForegroundColor Yellow
$context = $listener.GetContext()
$query = $context.Request.QueryString
$code = $query["code"]
$returnedState = $query["state"]
$oauthErr = $query["error"]

$html = "<html><body style='font-family:sans-serif;padding:40px'><h2>Otorisasi TikTok diterima!</h2><p>Anda dapat menutup tab ini dan kembali ke PowerShell.</p></body></html>"
$buf = [System.Text.Encoding]::UTF8.GetBytes($html)
$context.Response.ContentType = "text/html; charset=utf-8"
$context.Response.ContentLength64 = $buf.Length
$context.Response.OutputStream.Write($buf, 0, $buf.Length)
$context.Response.Close()
$listener.Stop()

if ($oauthErr) {
    throw "Otorisasi TikTok gagal/dibatalkan: $oauthErr"
}
if ($returnedState -ne $state -or [string]::IsNullOrWhiteSpace($code)) {
    throw "State OAuth tidak cocok atau authorization code kosong."
}

Write-Host "Menukar authorization code menjadi TIKTOK_REFRESH_TOKEN..." -ForegroundColor Cyan
$tokenResp = Invoke-RestMethod -Method Post -Uri "https://open.tiktokapis.com/v2/oauth/token/" `
    -ContentType "application/x-www-form-urlencoded" `
    -Body @{
        client_key    = $ClientKey
        client_secret = $ClientSecret
        code          = $code
        grant_type    = "authorization_code"
        redirect_uri  = $RedirectUri
        code_verifier = $codeVerifier
    }

if (-not $tokenResp.refresh_token) {
    throw ("Gagal mendapatkan refresh_token. Respons: " + ($tokenResp | ConvertTo-Json -Compress))
}

Set-Clipboard -Value $tokenResp.refresh_token
Write-Host "`nBERHASIL! TIKTOK_REFRESH_TOKEN sudah otomatis disalin ke Clipboard Anda!" -ForegroundColor Green
Write-Host "Sekarang Anda tinggal tekan Ctrl+V pada secret TIKTOK_REFRESH_TOKEN di GitHub Secrets." -ForegroundColor Green
Write-Host "Scope aktif: $($tokenResp.scope) | Berlaku ~$([math]::Round($tokenResp.refresh_expires_in / 86400)) hari`n"
