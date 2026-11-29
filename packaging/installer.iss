; Installeur Windows de Photobooth (Inno Setup 6.3 ou plus récent).
; Construction : voir packaging/build_windows.ps1  (ISCC /DAppVersion=1.0.0 [/DBundleDigiCam] packaging\installer.iss)
; /DBundleDigiCam : embarque l'installeur officiel de digiCamControl (téléchargé par build_windows.ps1 dans build\).

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppName "Photobooth"
#define AppExe "Photobooth.exe"

[Setup]
AppId={{A1F3B7C2-5D4E-4B7A-9C21-7E0F5B8D2A64}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Photobooth
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=..\dist-installer
OutputBaseFilename=Photobooth-Setup-{#AppVersion}
SetupIconFile=photobooth.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"
Name: "autostart"; Description: "Lancer Photobooth au démarrage de Windows (borne dédiée)"; GroupDescription: "Raccourcis :"; Flags: unchecked
#ifdef BundleDigiCam
Name: "digicam"; Description: "Installer digiCamControl (nécessaire pour piloter un Nikon / Canon par USB)"; GroupDescription: "Appareil photo :"; Check: NeedDigiCam
#endif

[Files]
Source: "..\dist\Photobooth\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "THIRD_PARTY.txt"; DestDir: "{app}\licenses"; Flags: ignoreversion
#ifdef BundleDigiCam
Source: "..\build\digiCamControlsetup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Tasks: digicam
Source: "..\build\digiCamControl-LICENSE.txt"; DestDir: "{app}\licenses"; Flags: ignoreversion skipifsourcedoesntexist
#endif

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon
Name: "{commonstartup}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: autostart

[Run]
#ifdef BundleDigiCam
Filename: "{tmp}\digiCamControlsetup.exe"; Parameters: "/SILENT /SUPPRESSMSGBOXES /NORESTART"; StatusMsg: "Installation de digiCamControl…"; Flags: waituntilterminated; Tasks: digicam
#endif
Filename: "{app}\{#AppExe}"; Description: "Lancer {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
function NeedDigiCam: Boolean;
begin
  Result := not DirExists(ExpandConstant('{commonpf32}\digiCamControl')) and
            not DirExists(ExpandConstant('{commonpf}\digiCamControl'));
end;
; Les données (réglages, événements, photos) vivent dans Documents\Photobooth : la désinstallation n'y touche pas.
