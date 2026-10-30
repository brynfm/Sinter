# A Windows notification for the coordinator mod (design §5.2). The words come in the environment, so no
# quoting can break them: CLAUDE_TOAST_TITLE, CLAUDE_TOAST_TEXT. A plain toast: the banner goes away by itself
# and the notification stays in Win+N (user 2026-10-13: no Dismiss to click). Sent as Windows PowerShell,
# whose AppId every Windows has registered: no module to install.
$title = $env:CLAUDE_TOAST_TITLE
$text = $env:CLAUDE_TOAST_TEXT
if (-not $title) { exit 2 }
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$escape = { param($s) [System.Security.SecurityElement]::Escape([string]$s) }
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml("<toast><visual><binding template='ToastGeneric'><text>$(& $escape $title)</text><text>$(& $escape $text)</text></binding></visual></toast>")
$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
