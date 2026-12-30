#define AppName "SMW Stream Tracker"
#define AppVersion "3.1.1"
#define AppPublisher "FredDOGG23"
#define AppExeName "SMWStreamTracker.exe"
#ifndef AppExeSource
  #define AppExeSource "..\dist\SMWStreamTracker.exe"
#endif

[Setup]
AppId={{E7C2CB0B-73BC-4DEA-8D78-90B9A3BA9CB6}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} Update {#AppVersion}
AppPublisher={#AppPublisher}
VersionInfoVersion={#AppVersion}.0
VersionInfoCompany={#AppPublisher}
VersionInfoDescription={#AppName} Update
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppVersion}
DefaultDirName={code:TrackerDefaultInstallDirectory}
UsePreviousAppDir=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=SMWStreamTracker_Update_{#AppVersion}
SetupIconFile=star_road.ico
WizardImageFile=
WizardSmallImageFile=
WizardStyle=modern dynamic polar includetitlebar hidebevels
WizardBackColor=#F2F0FB
WizardBackColorDynamicDark=#100F20
WizardSizePercent=130
DisableWelcomePage=no
Uninstallable=no
Compression=lzma2/ultra64
SolidCompression=yes
ArchiveExtraction=full
CloseApplications=yes
RestartApplications=no
MinVersion=10.0.17763
AppMutex=SMWStreamTrackerAppMutex

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "australian"; MessagesFile: "Australian.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[CustomMessages]
english.LaunchApp=Launch SMW Stream Tracker
english.NotInstalled1=SMW Stream Tracker is not installed in the expected location.
english.NotInstalled2=Use the complete installer for the first installation, then use this updater for future releases.
english.RollbackFolderError=Setup could not create the rollback folder. The update was stopped safely.
english.RollbackCopyError=Setup could not preserve the current app for rollback. The update was stopped safely.
english.RollbackHashError=Setup could not verify the saved rollback copy. The update was stopped safely.
english.StartupCheckFailed=The updated app could not start its window system. Setup restored the previous working version automatically.
australian.LaunchApp=Fire up SMW Stream Tracker
australian.NotInstalled1=SMW Stream Tracker is not installed where we expected, mate.
australian.NotInstalled2=Use the complete installer for the first go, then use this updater next time. Too easy.
australian.RollbackFolderError=Could not make the rollback folder. The update pulled up safely.
australian.RollbackCopyError=Could not keep the current app for rollback. The update pulled up safely.
australian.RollbackHashError=Could not verify the saved rollback copy. The update pulled up safely.
australian.StartupCheckFailed=The updated app could not start its window system. Setup put the previous working version back automatically.
spanish.LaunchApp=Iniciar SMW Stream Tracker
spanish.NotInstalled1=SMW Stream Tracker no está instalado en la ubicación esperada.
spanish.NotInstalled2=Usa el instalador completo para la primera instalación y después este actualizador.
spanish.RollbackFolderError=El instalador no pudo crear la carpeta de reversión. La actualización se detuvo de forma segura.
spanish.RollbackCopyError=El instalador no pudo conservar la aplicación actual para revertirla. La actualización se detuvo de forma segura.
spanish.RollbackHashError=El instalador no pudo verificar la copia guardada para la reversión. La actualización se detuvo de forma segura.
spanish.StartupCheckFailed=La aplicación actualizada no pudo iniciar su sistema de ventanas. El instalador restauró automáticamente la versión anterior que funcionaba.
french.LaunchApp=Lancer SMW Stream Tracker
french.NotInstalled1=SMW Stream Tracker n'est pas installé à l'emplacement attendu.
french.NotInstalled2=Utilisez d'abord le programme d'installation complet, puis ce programme de mise à jour.
french.RollbackFolderError=Le programme n'a pas pu créer le dossier de restauration. La mise à jour a été arrêtée en toute sécurité.
french.RollbackCopyError=Le programme n'a pas pu conserver l'application actuelle pour la restauration. La mise à jour a été arrêtée en toute sécurité.
french.RollbackHashError=Le programme n'a pas pu vérifier la copie de restauration enregistrée. La mise à jour a été arrêtée en toute sécurité.
french.StartupCheckFailed=L'application mise à jour n'a pas pu démarrer son système de fenêtres. Le programme a automatiquement restauré la version précédente fonctionnelle.
german.LaunchApp=SMW Stream Tracker starten
german.NotInstalled1=SMW Stream Tracker ist nicht am erwarteten Ort installiert.
german.NotInstalled2=Verwenden Sie zuerst das vollständige Installationsprogramm und danach diesen Updater.
german.RollbackFolderError=Der Rollback-Ordner konnte nicht erstellt werden. Das Update wurde sicher beendet.
german.RollbackCopyError=Die aktuelle App konnte nicht für den Rollback gesichert werden. Das Update wurde sicher beendet.
german.RollbackHashError=Die gespeicherte Rollback-Kopie konnte nicht überprüft werden. Das Update wurde sicher beendet.
german.StartupCheckFailed=Die aktualisierte App konnte ihr Fenstersystem nicht starten. Das Setup hat die vorherige funktionierende Version automatisch wiederhergestellt.
brazilianportuguese.LaunchApp=Iniciar o SMW Stream Tracker
brazilianportuguese.NotInstalled1=O SMW Stream Tracker não está instalado no local esperado.
brazilianportuguese.NotInstalled2=Use o instalador completo na primeira instalação e depois este atualizador.
brazilianportuguese.RollbackFolderError=O instalador não conseguiu criar a pasta de reversão. A atualização foi interrompida com segurança.
brazilianportuguese.RollbackCopyError=O instalador não conseguiu preservar o aplicativo atual para reversão. A atualização foi interrompida com segurança.
brazilianportuguese.RollbackHashError=O instalador não conseguiu verificar a cópia salva para reversão. A atualização foi interrompida com segurança.
brazilianportuguese.StartupCheckFailed=O aplicativo atualizado não conseguiu iniciar o sistema de janelas. O instalador restaurou automaticamente a versão anterior que funcionava.

english.RestoreFailed=The updated app could not start. Setup could not verify that your previous app was restored. Your backup folder is
australian.RestoreFailed=The updated app couldn't start. Setup couldn't verify that the previous app was restored. Your backup folder is
spanish.RestoreFailed=La aplicación actualizada no se inició. No se pudo verificar la restauración de la aplicación anterior. Carpeta de respaldo
french.RestoreFailed=Le démarrage a échoué. La restauration de la version précédente n’a pas pu être vérifiée. Dossier de sauvegarde
german.RestoreFailed=Die aktualisierte App konnte nicht starten. Die Wiederherstellung konnte nicht bestätigt werden. Sicherungsordner
brazilianportuguese.RestoreFailed=O aplicativo atualizado não iniciou. Não foi possível verificar a restauração da versão anterior. Pasta de backup

english.RoadStart=Start
english.RoadBackup=Back up
english.RoadInstall=Install
english.RoadVerify=Verify
english.RoadFinish=Finish
english.RoadStartup=Checking that SMW Stream Tracker can start…
australian.RoadStart=Start
australian.RoadBackup=Back up
australian.RoadInstall=Install
australian.RoadVerify=Verify
australian.RoadFinish=Finish
australian.RoadStartup=Checking that SMW Stream Tracker can start…
spanish.RoadStart=Inicio
spanish.RoadBackup=Respaldo
spanish.RoadInstall=Instalar
spanish.RoadVerify=Verificar
spanish.RoadFinish=Finalizar
spanish.RoadStartup=Comprobando que SMW Stream Tracker se inicia…
french.RoadStart=Début
french.RoadBackup=Sauvegarde
french.RoadInstall=Installer
french.RoadVerify=Vérifier
french.RoadFinish=Fin
french.RoadStartup=Vérification du démarrage de SMW Stream Tracker…
german.RoadStart=Start
german.RoadBackup=Sichern
german.RoadInstall=Installation
german.RoadVerify=Prüfen
german.RoadFinish=Fertig
german.RoadStartup=Start von SMW Stream Tracker wird geprüft…
brazilianportuguese.RoadStart=Início
brazilianportuguese.RoadBackup=Backup
brazilianportuguese.RoadInstall=Instalar
brazilianportuguese.RoadVerify=Verificar
brazilianportuguese.RoadFinish=Concluir
brazilianportuguese.RoadStartup=Verificando se o SMW Stream Tracker inicia…

[Files]
Source: "star_road_banner.png"; Flags: dontcopy noencryption
Source: "star_road_banner_light.png"; Flags: dontcopy noencryption
Source: "{#AppExeSource}"; DestDir: "{app}"; DestName: "{#AppExeName}"; Flags: ignoreversion restartreplace
Source: "star_road.ico"; DestDir: "{app}"; DestName: "StarRoad-v3.ico"; Flags: ignoreversion
; Permanent Tcl/Tk fallback used when one-file temporary extraction is blocked.
Source: "..\dist\runtime\tcl\*"; DestDir: "{app}\runtime\tcl"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\dist\runtime\tk\*"; DestDir: "{app}\runtime\tk"; Flags: ignoreversion recursesubdirs createallsubdirs
; Leave existing emulator cores untouched. RetroArch setup installs the core on demand.
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\docs\README.en.txt"; DestDir: "{app}"; DestName: "README.txt"; Flags: ignoreversion; Languages: english
Source: "..\docs\README.au.txt"; DestDir: "{app}"; DestName: "README.txt"; Flags: ignoreversion; Languages: australian
Source: "..\docs\README.es.txt"; DestDir: "{app}"; DestName: "README.txt"; Flags: ignoreversion; Languages: spanish
Source: "..\docs\README.fr.txt"; DestDir: "{app}"; DestName: "README.txt"; Flags: ignoreversion; Languages: french
Source: "..\docs\README.de.txt"; DestDir: "{app}"; DestName: "README.txt"; Flags: ignoreversion; Languages: german
Source: "..\docs\README.pt-BR.txt"; DestDir: "{app}"; DestName: "README.txt"; Flags: ignoreversion; Languages: brazilianportuguese
Source: "..\docs\README.en.txt"; DestDir: "{app}\Documentation"; Flags: ignoreversion
Source: "..\docs\README.au.txt"; DestDir: "{app}\Documentation"; Flags: ignoreversion
Source: "..\docs\README.es.txt"; DestDir: "{app}\Documentation"; Flags: ignoreversion
Source: "..\docs\README.fr.txt"; DestDir: "{app}\Documentation"; Flags: ignoreversion
Source: "..\docs\README.de.txt"; DestDir: "{app}\Documentation"; Flags: ignoreversion
Source: "..\docs\README.pt-BR.txt"; DestDir: "{app}\Documentation"; Flags: ignoreversion
Source: "..\release_tools\rollback_update.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "PRIVACY.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICE.txt"; DestDir: "{app}"; Flags: ignoreversion

[Code]
var
  UpdatedAppStartupCheckPassed: Boolean;
  PreviousAppHash: String;
  FailedStartupMessage: String;
  UpdaterFinishMask: TPanel;
  UpdaterFinishRow: TPanel;
  UpdaterFinishBox: TPanel;
  UpdaterFinishTick: TNewStaticText;
  UpdaterFinishLabel: TNewStaticText;
  LaunchUpdatedAppSelected: Boolean;

#include "StarRoadTheme.iss"

procedure ConfigureUpdaterTheme;
begin
  RoadLabels[0] := ExpandConstant('{cm:RoadStart}');
  RoadLabels[1] := ExpandConstant('{cm:RoadBackup}');
  RoadLabels[2] := ExpandConstant('{cm:RoadInstall}');
  RoadLabels[3] := ExpandConstant('{cm:RoadVerify}');
  RoadLabels[4] := ExpandConstant('{cm:RoadFinish}');
  ConfigureStarRoad(230);
end;

procedure RefreshUpdaterFinishRow;
begin
  if LaunchUpdatedAppSelected then
  begin
    UpdaterFinishRow.Color := StreamDeskSurfaceSelected;
    UpdaterFinishBox.Color := StreamDeskGreen;
    UpdaterFinishTick.Caption := '✓';
    UpdaterFinishLabel.Font.Color := StreamDeskText;
  end
  else
  begin
    UpdaterFinishRow.Color := StreamDeskSurface;
    UpdaterFinishBox.Color := StreamDeskSurfaceRaised;
    UpdaterFinishTick.Caption := '';
    UpdaterFinishLabel.Font.Color := StreamDeskMutedText;
  end;
end;

procedure ToggleUpdaterFinishRow(Sender: TObject);
begin
  LaunchUpdatedAppSelected := not LaunchUpdatedAppSelected;
  RefreshUpdaterFinishRow;
end;

procedure HideUpdaterNativeRunList;
begin
  { The updater deliberately has no postinstall [Run] entries.  Hide and }
  { park the unused native host so only the themed launch row can paint. }
  WizardForm.RunList.Visible := False;
  WizardForm.RunList.Enabled := False;
  WizardForm.RunList.Parent := WizardForm;
  WizardForm.RunList.Left := -WizardForm.RunList.Width - ScaleX(64);
  WizardForm.RunList.Top := -WizardForm.RunList.Height - ScaleY(64);
end;

procedure CreateUpdaterFinishRow;
var
  NativeRunLeft: Integer;
  NativeRunTop: Integer;
  NativeRunWidth: Integer;
begin
  NativeRunLeft := ScaleX(24);
  NativeRunTop := WizardForm.FinishedPage.ClientHeight - ScaleY(76);
  NativeRunWidth := WizardForm.FinishedPage.ClientWidth - 2 * NativeRunLeft;

  { Keep an opaque, bounded finish-row host so high-DPI text cannot bleed }
  { into the heading or the Finish button area. }
  UpdaterFinishMask := TPanel.Create(WizardForm);
  UpdaterFinishMask.Parent := WizardForm.FinishedPage;
  UpdaterFinishMask.Left := NativeRunLeft;
  UpdaterFinishMask.Top := NativeRunTop - ScaleY(4);
  UpdaterFinishMask.Width := NativeRunWidth;
  UpdaterFinishMask.Height := ScaleY(70);
  UpdaterFinishMask.Caption := '';
  RoadPanel(UpdaterFinishMask, StreamDeskBackground);
  UpdaterFinishMask.BevelOuter := bvNone;

  UpdaterFinishRow := TPanel.Create(WizardForm);
  UpdaterFinishRow.Parent := UpdaterFinishMask;
  UpdaterFinishRow.Left := 0;
  UpdaterFinishRow.Top := ScaleY(4);
  UpdaterFinishRow.Width := UpdaterFinishMask.Width;
  UpdaterFinishRow.Height := ScaleY(58);
  RoadPanel(UpdaterFinishRow, StreamDeskSurface);
  UpdaterFinishRow.Caption := '';
  UpdaterFinishRow.BevelOuter := bvNone;
  UpdaterFinishRow.OnClick := @ToggleUpdaterFinishRow;

  UpdaterFinishBox := TPanel.Create(WizardForm);
  UpdaterFinishBox.Parent := UpdaterFinishRow;
  UpdaterFinishBox.Left := ScaleX(12);
  UpdaterFinishBox.Top := (UpdaterFinishRow.Height - ScaleY(26)) div 2;
  UpdaterFinishBox.Width := ScaleX(26);
  UpdaterFinishBox.Height := ScaleY(26);
  RoadPanel(UpdaterFinishBox, StreamDeskGreen);
  UpdaterFinishBox.Caption := '';
  UpdaterFinishBox.BevelOuter := bvNone;
  UpdaterFinishBox.OnClick := @ToggleUpdaterFinishRow;

  UpdaterFinishTick := TNewStaticText.Create(WizardForm);
  UpdaterFinishTick.Parent := UpdaterFinishBox;
  UpdaterFinishTick.Left := 0;
  UpdaterFinishTick.Top := 0;
  UpdaterFinishTick.Width := UpdaterFinishBox.Width;
  UpdaterFinishTick.Height := UpdaterFinishBox.Height;
  UpdaterFinishTick.AutoSize := False;
  UpdaterFinishTick.Alignment := taCenter;
  RoadLabel(UpdaterFinishTick, StreamDeskBackground);
  UpdaterFinishTick.Font.Name := 'Segoe UI Symbol';
  UpdaterFinishTick.Font.Size := 12;
  UpdaterFinishTick.Font.Style := [fsBold];
  UpdaterFinishTick.OnClick := @ToggleUpdaterFinishRow;

  UpdaterFinishLabel := TNewStaticText.Create(WizardForm);
  UpdaterFinishLabel.Parent := UpdaterFinishRow;
  UpdaterFinishLabel.Left := ScaleX(52);
  UpdaterFinishLabel.Top := (UpdaterFinishRow.Height - ScaleY(30)) div 2;
  UpdaterFinishLabel.Width := UpdaterFinishRow.Width - ScaleX(64);
  UpdaterFinishLabel.Height := ScaleY(30);
  UpdaterFinishLabel.AutoSize := False;
  UpdaterFinishLabel.Caption := ExpandConstant('{cm:LaunchApp}');
  UpdaterFinishLabel.Font.Style := [fsBold];
  RoadLabel(UpdaterFinishLabel, StreamDeskText);
  UpdaterFinishLabel.AdjustHeight;
  UpdaterFinishLabel.Top := (UpdaterFinishRow.Height - UpdaterFinishLabel.Height) div 2;
  UpdaterFinishLabel.OnClick := @ToggleUpdaterFinishRow;

  HideUpdaterNativeRunList;
  RefreshUpdaterFinishRow;
end;

procedure InitializeWizard;
begin
  LaunchUpdatedAppSelected := True;
  ConfigureUpdaterTheme;
  CreateUpdaterFinishRow;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpWelcome then RoadStep(0, False);
  if CurPageID = wpInstalling then RoadStep(2, False);
  if CurPageID = wpFinished then
  begin
    if not UpdatedAppStartupCheckPassed then
    begin
      LaunchUpdatedAppSelected := False;
      WizardForm.FinishedHeadingLabel.Caption := ExpandConstant('{#AppName}');
      WizardForm.FinishedLabel.Caption := FailedStartupMessage;
      RoadMessage(WizardForm.FinishedPage, WizardForm.FinishedHeadingLabel, WizardForm.FinishedLabel);
      RoadLabel(WizardForm.FinishedHeadingLabel, RoadColor('#FF909F', '#B23354'));
      UpdaterFinishMask.Visible := False;
      UpdaterFinishRow.Visible := False;
      Exit;
    end;
    RoadStep(4, False);
    RoadMessage(WizardForm.FinishedPage, WizardForm.FinishedHeadingLabel, WizardForm.FinishedLabel);
    HideUpdaterNativeRunList;
    UpdaterFinishMask.BringToFront;
    UpdaterFinishRow.BringToFront;
    RefreshUpdaterFinishRow;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  ResultCode: Integer;
begin
  Result := True;
  if (CurPageID = wpFinished) and
     UpdatedAppStartupCheckPassed and
     LaunchUpdatedAppSelected then
  begin
    ResultCode := -1;
    Exec(
      ExpandConstant('{app}\{#AppExeName}'),
      '',
      ExpandConstant('{app}'),
      SW_SHOWNORMAL,
      ewNoWait,
      ResultCode
    );
  end;
end;

function SetEnvironmentVariable(
  lpName: String;
  lpValue: String
): Boolean;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

function InitializeSetup(): Boolean;
begin
  { The updater can be started by the PyInstaller one-file app and inherit
    its temporary _MEI extraction folder.  Force the newly installed app to
    start as an independent process so it never looks for the old python DLL
    after that temporary folder has been removed. }
  SetEnvironmentVariable('PYINSTALLER_RESET_ENVIRONMENT', '1');
  UpdatedAppStartupCheckPassed := False;
  Result := True;
end;

function UpdatedAppPassedStartupCheck(): Boolean;
begin
  Result := UpdatedAppStartupCheckPassed and LaunchUpdatedAppSelected;
end;

function TrackerLocalAppData(): String;
begin
  Result := Trim(GetEnv('LOCALAPPDATA'));
  if Result = '' then
    Result := ExpandConstant('{localappdata}');
end;

function TrackerDefaultInstallDirectory(Param: String): String;
begin
  Result := AddBackslash(TrackerLocalAppData()) + 'Programs\SMW Stream Tracker';
end;

function TrackerRollbackDirectory(): String;
begin
  Result := AddBackslash(TrackerLocalAppData()) + 'SMWStreamTracker\Rollback';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  CurrentExe: String;
  RollbackDir: String;
  PreviousExe: String;
  PreviousHash: String;
  CurrentHash: String;
begin
  Result := '';
  RoadStep(1, False);
  CurrentExe := ExpandConstant('{app}\{#AppExeName}');
  if not FileExists(CurrentExe) then
    Result := ExpandConstant('{cm:NotInstalled1}') + #13#10#13#10 +
      ExpandConstant('{cm:NotInstalled2}')
  else
  begin
    RollbackDir := TrackerRollbackDirectory();
    PreviousExe := RollbackDir + '\SMWStreamTracker_previous.exe';
    PreviousHash := RollbackDir + '\SMWStreamTracker_previous.sha256';
    if not ForceDirectories(RollbackDir) then
      Result := ExpandConstant('{cm:RollbackFolderError}')
    else if not CopyFile(CurrentExe, PreviousExe, False) then
      Result := ExpandConstant('{cm:RollbackCopyError}')
    else
    begin
      try
        CurrentHash := GetSHA256OfFile(CurrentExe);
        if (Length(CurrentHash) <> 64) or
           (GetSHA256OfFile(PreviousExe) <> CurrentHash) or
           (not SaveStringToFile(PreviousHash, Lowercase(CurrentHash) + #13#10, False)) then
          Result := ExpandConstant('{cm:RollbackHashError}')
        else
          PreviousAppHash := CurrentHash;
      except
        Result := ExpandConstant('{cm:RollbackHashError}');
      end;
    end;
  end;
  if Result <> '' then RoadStep(1, True);
end;

function RestorePreviousApp(const PreviousExecutable, AppExecutable: String): Boolean;
begin
  Result := False;
  try
    if (Length(PreviousAppHash) <> 64) or not FileExists(PreviousExecutable) then Exit;
    if GetSHA256OfFile(PreviousExecutable) <> PreviousAppHash then Exit;
    if not CopyFile(PreviousExecutable, AppExecutable, False) then Exit;
    Result := GetSHA256OfFile(AppExecutable) = PreviousAppHash;
  except
    Log('Could not verify the restored executable. ' + GetExceptionMessage);
  end;
end;

function GetCustomSetupExitCode(): Integer;
begin
  Result := 0;
  if FailedStartupMessage <> '' then Result := 1;
end;

procedure NotifyTrackerIconChanged(Event, Flags: Cardinal; Path: String; Unused: Integer);
  external 'SHChangeNotify@shell32.dll stdcall';

procedure RefreshTrackerShortcut(const LinkPath, AppExecutable, IconPath: String);
var
  Shell, Link: Variant;
  Target, OldIcon: String;
begin
  { Older shortcuts inherit the icon cached for the EXE. Preserve missing
    shortcuts, other targets, custom icons, and all launch parameters. }
  if not FileExists(LinkPath) then Exit;
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(LinkPath);
    Target := Link.TargetPath;
    if CompareText(Target, AppExecutable) <> 0 then Exit;
    OldIcon := Link.IconLocation;
    OldIcon := Trim(OldIcon);
    if (OldIcon <> '') and (OldIcon <> ',0') and (OldIcon <> ', 0') and
       (CompareText(OldIcon, AppExecutable + ',0') <> 0) and
       (CompareText(OldIcon, AppExecutable + ', 0') <> 0) then Exit;
    Link.IconLocation := IconPath + ',0';
    Link.Save;
    NotifyTrackerIconChanged($2000, $0005, LinkPath, 0);
  except
    Log('Could not refresh tracker shortcut icon. ' + GetExceptionMessage);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  AppExecutable: String;
  IconPath: String;
  PreviousExecutable: String;
  ResultCode: Integer;
begin
  if CurStep <> ssPostInstall then
    Exit;

  RoadStep(3, False);
  WizardForm.FileNameLabel.Caption := '';
  WizardForm.StatusLabel.Caption := ExpandConstant('{cm:RoadStartup}');
  WizardForm.StatusLabel.Repaint;
  AppExecutable := ExpandConstant('{app}\{#AppExeName}');
  PreviousExecutable := TrackerRollbackDirectory() + '\SMWStreamTracker_previous.exe';
  ResultCode := -1;
  UpdatedAppStartupCheckPassed := Exec(
    AppExecutable,
    '--startup-check',
    ExpandConstant('{app}'),
    SW_HIDE,
    ewWaitUntilTerminated,
    ResultCode
  ) and (ResultCode = 0);

  if UpdatedAppStartupCheckPassed then
  begin
    IconPath := ExpandConstant('{app}\StarRoad-v3.ico');
    RefreshTrackerShortcut(ExpandConstant('{userdesktop}\SMW Stream Tracker.lnk'),
      AppExecutable, IconPath);
    RefreshTrackerShortcut(ExpandConstant('{userprograms}\SMW Stream Tracker\SMW Stream Tracker.lnk'),
      AppExecutable, IconPath);
    NotifyTrackerIconChanged($2000, $0005, AppExecutable, 0);
  end
  else
  begin
    RoadStep(3, True);
    if RestorePreviousApp(PreviousExecutable, AppExecutable) then
      FailedStartupMessage := ExpandConstant('{cm:StartupCheckFailed}')
    else
      FailedStartupMessage := ExpandConstant('{cm:RestoreFailed}') + #13#10 + TrackerRollbackDirectory();
    Log(FailedStartupMessage);
    SuppressibleMsgBox(FailedStartupMessage, mbError, MB_OK, IDOK);
  end;
end;
