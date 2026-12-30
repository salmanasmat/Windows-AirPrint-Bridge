#define MyAppName "AirPrint Bridge"
#define MyAppVersion "1.4.4"
#define MyAppPublisher "Salman Asmat"
#define MyAppExeName "AirPrintBridge.exe"
#define MyAppDir "C:\Program Files\AirPrintBridge"

[Setup]
AppId={{D370A1A2-5678-4321-ABCD-B1C2A3D4E5F6}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={#MyAppDir}
OutputDir=.\Release
OutputBaseFilename=AirPrintBridge_Setup_v{#MyAppVersion}
Compression=lzma
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
CloseApplications=no
UninstallLogMode=overwrite

[Tasks]
Name: "firewall"; Description: "Add Windows Firewall rules for AirPrint / IPP (TCP 631 & UDP 5353)"; GroupDescription: "Network Configuration:"

[Files]
Source: "dist\AirPrintBridge.exe"; DestDir: "{app}"; Flags: ignoreversion

[Run]
Filename: "netsh.exe"; Parameters: "advfirewall firewall delete rule name=""AirPrint Bridge - IPP (TCP 631)"""; Flags: runhidden waituntilterminated; Tasks: firewall
Filename: "netsh.exe"; Parameters: "advfirewall firewall delete rule name=""AirPrint Bridge - mDNS (UDP 5353)"""; Flags: runhidden waituntilterminated; Tasks: firewall
Filename: "netsh.exe"; Parameters: "advfirewall firewall add rule name=""AirPrint Bridge - IPP (TCP 631)"" dir=in action=allow protocol=TCP localport=631 remoteip=localsubnet profile=any"; Flags: runhidden waituntilterminated; Tasks: firewall
Filename: "netsh.exe"; Parameters: "advfirewall firewall add rule name=""AirPrint Bridge - mDNS (UDP 5353)"" dir=in action=allow protocol=UDP localport=5353 remoteip=localsubnet profile=any"; Flags: runhidden waituntilterminated; Tasks: firewall

[UninstallRun]
Filename: "{app}\{#MyAppExeName}"; Parameters: "stop"; Flags: runhidden waituntilterminated; RunOnceId: "StopService"
Filename: "{app}\{#MyAppExeName}"; Parameters: "remove"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveService"
Filename: "netsh.exe"; Parameters: "advfirewall firewall delete rule name=""AirPrint Bridge - IPP (TCP 631)"""; Flags: runhidden waituntilterminated; RunOnceId: "RemoveFirewallIPP"
Filename: "netsh.exe"; Parameters: "advfirewall firewall delete rule name=""AirPrint Bridge - mDNS (UDP 5353)"""; Flags: runhidden waituntilterminated; RunOnceId: "RemoveFirewallMDNS"

[Code]
var
  BackupDir: String;
  HadService, WasRunning, Started: Boolean;

function RunPS(Command: String): Integer;
var
  Code: Integer;
begin
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -Command "$ErrorActionPreference = ''Stop''; ' +
    Command + '"', '', SW_HIDE, ewWaitUntilTerminated, Code) then
    RaiseException('Cannot run Windows PowerShell to manage AirPrint Bridge.');
  Result := Code;
end;

procedure SaveFile(Name: String);
var
  Src, Dest: String;
begin
  Src := ExpandConstant('{app}\') + Name;
  if not FileExists(Src) then Exit;
  if BackupDir = '' then begin
    BackupDir := ExpandConstant('{localappdata}\AirPrintBridge\Backups\') +
      GetDateTimeString('yyyymmdd-hhnnss-zzz', '-', '-');
    if DirExists(BackupDir) or not ForceDirectories(BackupDir) then
      RaiseException('Cannot create backup folder: ' + BackupDir);
    Log('Upgrade backup: ' + BackupDir);
  end;
  Dest := AddBackslash(BackupDir) + Name;
  if not FileCopy(Src, Dest, True) then
    RaiseException('Cannot back up ' + Src);
  if GetSHA256OfFile(Src) <> GetSHA256OfFile(Dest) then
    RaiseException('Backup verification failed for ' + Src);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
  Previous: String;
begin
  Result := '';
  if RegQueryStringValue(HKLM64,
    'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{D370A1A2-5678-4321-ABCD-B1C2A3D4E5F6}_is1',
    'InstallLocation', Previous) and (Previous <> '') and
    (CompareText(RemoveBackslashUnlessRoot(Previous), ExpandConstant('{app}')) <> 0) then begin
    Result := 'Upgrade in the existing installation folder: ' + Previous;
    Exit;
  end;
  try
    // Keep the service registration and the two user files in place.
    Code := RunPS('$s = Get-Service AirPrintBridge -ErrorAction SilentlyContinue; ' +
      'if (!$s) {exit 10}; if ($s.Status -eq ''Stopped'') {exit 11}; ' +
      'Stop-Service AirPrintBridge; $s.WaitForStatus(''Stopped'', [TimeSpan]::FromSeconds(30)); exit 12');
    if (Code < 10) or (Code > 12) then
      RaiseException('Could not stop the AirPrint Bridge service.');
    HadService := Code <> 10;
    WasRunning := WasRunning or (Code = 12);
    BackupDir := '';
    SaveFile('config.json');
    SaveFile('airprint_bridge.log');
  except
    Result := GetExceptionMessage;
  end;
end;

procedure CheckFile(Name: String);
var
  Src, Dest: String;
begin
  if BackupDir = '' then Exit;
  Src := AddBackslash(BackupDir) + Name;
  if not FileExists(Src) then Exit;
  Dest := ExpandConstant('{app}\') + Name;
  if not FileExists(Dest) then
    if not FileCopy(Src, Dest, True) then RaiseException('Cannot restore ' + Dest);
  if GetSHA256OfFile(Src) <> GetSHA256OfFile(Dest) then
    RaiseException('File changed during setup. Backup: ' + Src);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
  Action: String;
begin
  if CurStep <> ssPostInstall then Exit;
  CheckFile('config.json');
  CheckFile('airprint_bridge.log');
  if HadService then Action := 'update' else Action := 'install';
  if not Exec(ExpandConstant('{app}\{#MyAppExeName}'), '--startup auto ' + Action,
    '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    RaiseException('Service registration failed. Check airprint_bridge.log.');
  if RunPS('Start-Service AirPrintBridge') <> 0 then
    RaiseException('Cannot start AirPrint Bridge. Check the printer and airprint_bridge.log.');
  Started := True;
end;

procedure DeinitializeSetup();
begin
  if WasRunning and not Started then
    RunPS('Start-Service AirPrintBridge');
end;
