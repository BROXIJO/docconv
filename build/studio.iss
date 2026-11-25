; Установщик DocConv Studio (Inno Setup 6). Собирается из tools\build_studio.py:
;   ISCC /DAppVersion=2.0.0 /DStage=...\DocConv Studio [/DLibreOfficeMsi=...msi | /DLite] studio.iss

#ifndef AppVersion
  #define AppVersion "2.0.0"
#endif
#ifndef Stage
  #define Stage "studio\stage\DocConv Studio"
#endif
#define AppName "DocConv Studio"
#define AppExe "DocConvStudio.exe"

[Setup]
AppId={{9E3A71C4-5B2D-4F86-A0E7-3C1D8B6F2A94}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=DocConv
AppComments=Редактор PDF: страницы, правка, подписи, формы, сокрытие, сравнение, OCR; экспорт в Word и Excel
; путь латиницей: Tesseract OCR не работает с не-ASCII путями
DefaultDirName={autopf}\DocConv Studio
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
; без прав администратора: установщик /CURRENTUSER — только для себя (LibreOffice тогда не ставится)
PrivilegesRequiredOverridesAllowed=commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#ifdef Lite
OutputBaseFilename=DocConvStudio-Lite-{#AppVersion}
#else
OutputBaseFilename=DocConvStudio-Setup-{#AppVersion}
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
ChangesAssociations=yes

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать значок на рабочем столе"; GroupDescription: "Значки:"
Name: "openwith"; Description: "Добавить DocConv Studio в меню «Открыть с помощью» для PDF (программа по умолчанию не меняется)"; GroupDescription: "Файлы:"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#ifdef LibreOfficeMsi
Source: "{#LibreOfficeMsi}"; DestDir: "{tmp}"; DestName: "libreoffice.msi"; Flags: deleteafterinstall; Check: NeedLibreOffice
#endif

[Registry]
Root: HKA; Subkey: "Software\Classes\DocConvStudio.pdf"; ValueType: string; ValueData: "Документ PDF (DocConv Studio)"; Flags: uninsdeletekey; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\DocConvStudio.pdf\DefaultIcon"; ValueType: string; ValueData: "{app}\{#AppExe},0"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\DocConvStudio.pdf\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "DocConvStudio.pdf"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""; Flags: uninsdeletekey; Tasks: openwith

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\resources\app.ico"
Name: "{autoprograms}\Исходный код и лицензии ({#AppName})"; Filename: "{app}\source"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\resources\app.ico"; Tasks: desktopicon

[Run]
#ifdef LibreOfficeMsi
Filename: "msiexec.exe"; \
  Parameters: "/i ""{tmp}\libreoffice.msi"" /qn /norestart ALLUSERS=1 CREATEDESKTOPLINK=0 REGISTER_NO_MSO_TYPES=1 ISCHECKFORPRODUCTUPDATES=0 QUICKSTART=0 RebootYesNo=No"; \
  StatusMsg: "Устанавливается LibreOffice (нужен для открытия Word и Excel как страниц)…"; \
  Flags: waituntilterminated; Check: NeedLibreOffice
#endif
Filename: "{app}\{#AppExe}"; Description: "Запустить {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
function LibreOfficeInstalled: Boolean;
begin
  Result := RegKeyExists(HKLM, 'SOFTWARE\LibreOffice\UNO\InstallPath')
    or FileExists(ExpandConstant('{commonpf64}\LibreOffice\program\soffice.exe'))
    or FileExists(ExpandConstant('{commonpf32}\LibreOffice\program\soffice.exe'));
end;

function NeedLibreOffice: Boolean;
begin
  Result := (not LibreOfficeInstalled) and IsAdminInstallMode;
end;

#ifdef Lite
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssDone) and (not WizardSilent) and NeedLibreOffice then
    MsgBox('DocConv Studio установлен. Чтобы открывать файлы Word и Excel как страницы, нужен бесплатный ' +
           'LibreOffice — он не найден. Скачать: https://ru.libreoffice.org/download/' + #13#10 +
           'PDF и изображения открываются и без него.', mbInformation, MB_OK);
end;
#endif
