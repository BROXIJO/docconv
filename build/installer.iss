; Установщик «Конвертер-редактор документов» (Inno Setup 6)
; Собирается из tools\build_release.py:  ISCC /DAppVersion=1.0.0 /DLibreOfficeMsi=...msi installer.iss

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppName "Конвертер-редактор документов"
#define AppExe "DocConv.exe"
#define Dist "dist\DocConv"

[Setup]
AppId={{6B0C8E4A-3D7F-4E52-9A1B-D0C0E2F5A7B1}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=DocConv
AppComments=PDF → Word и Excel с сохранением верстки
; путь латиницей: Tesseract OCR не работает с не-ASCII путями
DefaultDirName={autopf}\DocConv
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#ifdef Lite
; облегчённое обновление: без LibreOffice (у тех, кто ставил полную версию, он уже есть)
OutputBaseFilename=DocConv-Update-{#AppVersion}
#else
OutputBaseFilename=DocConv-Setup-{#AppVersion}
#endif
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
LicenseFile=licenses\agpl-3.0.txt
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern
ShowLanguageDialog=no
CloseApplications=yes
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName} — установщик

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать значок на рабочем столе"; GroupDescription: "Значки:"

[Files]
Source: "{#Dist}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#ifdef LibreOfficeMsi
Source: "{#LibreOfficeMsi}"; DestDir: "{tmp}"; DestName: "libreoffice.msi"; Flags: deleteafterinstall; Check: NeedLibreOffice
#endif

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autoprograms}\Исходный код и лицензии ({#AppName})"; Filename: "{app}\source"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
#ifdef LibreOfficeMsi
; LibreOffice — тихо, без значков, не перехватывая открытие файлов Word/Excel
Filename: "msiexec.exe"; \
  Parameters: "/i ""{tmp}\libreoffice.msi"" /qn /norestart ALLUSERS=1 CREATEDESKTOPLINK=0 REGISTER_NO_MSO_TYPES=1 ISCHECKFORPRODUCTUPDATES=0 QUICKSTART=0 RebootYesNo=No"; \
  StatusMsg: "Устанавливается LibreOffice (нужен для открытия DOCX/XLSX, сохранения в PDF и проверки качества)…"; \
  Flags: waituntilterminated; Check: NeedLibreOffice
#endif
Filename: "{app}\{#AppExe}"; Description: "Запустить {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\docconv"

[Code]
function LibreOfficeInstalled: Boolean;
begin
  Result := RegKeyExists(HKLM, 'SOFTWARE\LibreOffice\UNO\InstallPath')
    or FileExists(ExpandConstant('{commonpf64}\LibreOffice\program\soffice.exe'))
    or FileExists(ExpandConstant('{commonpf32}\LibreOffice\program\soffice.exe'));
end;

function NeedLibreOffice: Boolean;
begin
  Result := not LibreOfficeInstalled;
end;

#ifdef Lite
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssDone) and (not WizardSilent) and NeedLibreOffice then
    MsgBox('Программа обновлена. Для открытия DOCX/XLSX, сохранения в PDF и проверки качества нужен ' +
           'бесплатный LibreOffice — он не найден. Скачать: https://ru.libreoffice.org/download/',
           mbInformation, MB_OK);
end;
#endif
