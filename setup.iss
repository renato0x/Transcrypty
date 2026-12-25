; Transcrypty — Inno Setup Script
; renato0x

#define MyAppName "Transcrypty"
#ifndef MyAppVersion
#define MyAppVersion "1.0.0"
#endif
#define MyAppPublisher "renato0x"
#define MyAppURL "https://github.com/renato0x/Transcrypty"

[Setup]
AppId={{F4A7B3C2-8D5E-4F1A-9B6C-3E2D5A8F7B1C}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=.
OutputBaseFilename=Transcrypty_v{#MyAppVersion}_Setup
Compression=lzma2/max
SolidCompression=yes
UninstallDisplayIcon={app}\Transcrypty.exe
UninstallDisplayName={#MyAppName}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
CloseApplications=yes
RestartApplications=yes
DisableDirPage=auto
DisableFinishedPage=no
SetupIconFile=logo.ico

VersionInfoVersion={#MyAppVersion}.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=Transcrypty — Local speech transcription

WizardImageFile=banner.bmp
WizardSmallImageFile=small.bmp
WizardStyle=modern

[Languages]
Name: "portuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
portuguese.WelcomeLabel1=Bem-vindo ao {#MyAppName} {#MyAppVersion}
portuguese.WelcomeLabel2=Este assistente instalará o {#MyAppName} no seu computador.%n%nTranscrição de voz local, privada e em tempo real.
english.WelcomeLabel1=Welcome to {#MyAppName} {#MyAppVersion}
english.WelcomeLabel2=This will install {#MyAppName} on your computer.%n%nLightweight, private, offline speech transcription.

[CustomMessages]
portuguese.TaskGroupShortcuts=Atalhos:
portuguese.TaskGroupSystem=Sistema:
portuguese.TaskDesktop=Criar atalho na Área de Trabalho
portuguese.TaskAutostart=Iniciar com o Windows
portuguese.TaskLayoutToggle=Desativar troca de layout de teclado do Windows via Ctrl+Shift
portuguese.AppComment=Transcrypty — Transcrição de voz local
portuguese.UninstallName=Desinstalar Transcrypty
portuguese.RunDescription=Executar Transcrypty agora
portuguese.PerfPageTitle=Desempenho
portuguese.PerfPageDesc=Hardware detectado e perfil recomendado de transcrição.
portuguese.PerfHardwareHeader=Hardware detectado:
portuguese.PerfRamLabel=Memória RAM
portuguese.PerfCoresLabel=Núcleos lógicos
portuguese.PerfYes=Sim
portuguese.PerfNo=Não
portuguese.PerfGpuNone=Não detectada / integrada
portuguese.PerfGpuPending=Aceleração por GPU: em breve (1.1)
portuguese.PerfWarnHeader=Atenção — requisitos mínimos não atendidos:
portuguese.PerfWarn64Bit=• Windows 64 bits é obrigatório.
portuguese.PerfWarnAvx2=• Processador com instruções AVX2 é obrigatório.
portuguese.PerfWarnRam=• Pelo menos 4 GB de memória RAM são necessários.
portuguese.PerfWarnDisk=• Pelo menos ~1 GB de espaço livre em disco é recomendado.
portuguese.PerfProfileHeader=Escolha o perfil de desempenho (ajuste de threads e intervalo de atualização):
portuguese.PerfRecommended=Recomendado
portuguese.PerfEconomy=Econômico — 2 threads, 600 ms (menor uso de CPU)
portuguese.PerfBalanced=Equilibrado — 4 threads, 400 ms (uso moderado)
portuguese.PerfMax=Máximo — 6 threads, 300 ms (menor latência)

english.TaskGroupShortcuts=Shortcuts:
english.TaskGroupSystem=System:
english.TaskDesktop=Create a &desktop shortcut
english.TaskAutostart=Start with Windows
english.TaskLayoutToggle=Disable Windows Ctrl+Shift keyboard layout switching
english.AppComment=Transcrypty — Local speech transcription
english.UninstallName=Uninstall Transcrypty
english.RunDescription=Run Transcrypty now
english.PerfPageTitle=Performance
english.PerfPageDesc=Detected hardware and recommended transcription profile.
english.PerfHardwareHeader=Detected hardware:
english.PerfRamLabel=RAM
english.PerfCoresLabel=Logical cores
english.PerfYes=Yes
english.PerfNo=No
english.PerfGpuNone=Not detected / integrated
english.PerfGpuPending=GPU acceleration: coming soon (1.1)
english.PerfWarnHeader=Warning — minimum requirements not met:
english.PerfWarn64Bit=• 64-bit Windows is required.
english.PerfWarnAvx2=• CPU with AVX2 instructions is required.
english.PerfWarnRam=• At least 4 GB of RAM is required.
english.PerfWarnDisk=• At least ~1 GB of free disk space is recommended.
english.PerfProfileHeader=Choose a performance profile (threads and streaming step interval):
english.PerfRecommended=Recommended
english.PerfEconomy=Economy — 2 threads, 600 ms (lower CPU usage)
english.PerfBalanced=Balanced — 4 threads, 400 ms (moderate usage)
english.PerfMax=Max — 6 threads, 300 ms (lowest latency)

[Files]
Source: "dist\Transcrypty\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Tasks]
Name: "desktopicon"; Description: "{cm:TaskDesktop}"; GroupDescription: "{cm:TaskGroupShortcuts}"; Flags: checkedonce
Name: "autostart"; Description: "{cm:TaskAutostart}"; GroupDescription: "{cm:TaskGroupSystem}"; Flags: unchecked
Name: "layouttoggle"; Description: "{cm:TaskLayoutToggle}"; GroupDescription: "{cm:TaskGroupSystem}"; Flags: unchecked

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Transcrypty"; ValueData: """{app}\Transcrypty.exe"""; Flags: uninsdeletevalue; Tasks: autostart
Root: HKCU; Subkey: "Keyboard Layout\Toggle"; ValueType: string; ValueName: "Hotkey"; ValueData: "3"; Tasks: layouttoggle
Root: HKCU; Subkey: "Keyboard Layout\Toggle"; ValueType: string; ValueName: "Language Hotkey"; ValueData: "3"; Tasks: layouttoggle

[Icons]
Name: "{userdesktop}\Transcrypty"; Filename: "{app}\Transcrypty.exe"; WorkingDir: "{app}"; Tasks: desktopicon; Comment: "{cm:AppComment}"
Name: "{group}\Transcrypty"; Filename: "{app}\Transcrypty.exe"; WorkingDir: "{app}"; Comment: "{cm:AppComment}"
Name: "{group}\{cm:UninstallName}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\Transcrypty.exe"; Description: "{cm:RunDescription}"; Flags: nowait postinstall skipifsilent shellexec

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
const
  PF_AVX2_INSTRUCTIONS_AVAILABLE = 40;
  MIN_RAM_GB = 4.0;
  MIN_DISK_MB = 1024;

type
  TMemoryStatusEx = record
    dwLength: DWORD;
    dwMemoryLoad: DWORD;
    ullTotalPhys: Int64;
    ullAvailPhys: Int64;
    ullTotalPageFile: Int64;
    ullAvailPageFile: Int64;
    ullTotalVirtual: Int64;
    ullAvailVirtual: Int64;
    ullAvailExtendedVirtual: Int64;
  end;

  TSystemInfo = record
    wProcessorArchitecture: Word;
    wReserved: Word;
    dwPageSize: DWORD;
    lpMinimumApplicationAddress: LongWord;
    lpMaximumApplicationAddress: LongWord;
    dwActiveProcessorMask: LongWord;
    dwNumberOfProcessors: DWORD;
    dwProcessorType: DWORD;
    dwAllocationGranularity: DWORD;
    wProcessorLevel: Word;
    wProcessorRevision: Word;
  end;

function GlobalMemoryStatusEx(var lpBuffer: TMemoryStatusEx): BOOL;
  external 'GlobalMemoryStatusEx@kernel32.dll stdcall';
procedure GetSystemInfo(var lpSystemInfo: TSystemInfo);
  external 'GetSystemInfo@kernel32.dll stdcall';
function IsProcessorFeaturePresent(ProcessorFeature: DWORD): BOOL;
  external 'IsProcessorFeaturePresent@kernel32.dll stdcall';

var
  PerfPage: TWizardPage;
  HardwareLabel: TNewStaticText;
  WarnLabel: TNewStaticText;
  ProfileHeaderLabel: TNewStaticText;
  RadioEconomy: TNewRadioButton;
  RadioBalanced: TNewRadioButton;
  RadioMax: TNewRadioButton;
  DetectedRamGB: Double;
  DetectedCores: Integer;
  DetectedAVX2: Boolean;
  DetectedGpuName: String;
  DetectedHasNvidia: Boolean;

function DetectRamGB: Double;
var
  MemStat: TMemoryStatusEx;
begin
  Result := 0.0;
  try
    MemStat.dwLength := SizeOf(MemStat);
    if GlobalMemoryStatusEx(MemStat) then
      Result := MemStat.ullTotalPhys / (1024.0 * 1024.0 * 1024.0);
  except
    Result := 0.0;
  end;
end;

function DetectLogicalCores: Integer;
var
  SysInfo: TSystemInfo;
begin
  Result := 1;
  try
    GetSystemInfo(SysInfo);
    if SysInfo.dwNumberOfProcessors > 0 then
      Result := Integer(SysInfo.dwNumberOfProcessors);
  except
    Result := 1;
  end;
end;

function DetectAVX2: Boolean;
begin
  Result := False;
  try
    Result := IsProcessorFeaturePresent(PF_AVX2_INSTRUCTIONS_AVAILABLE);
  except
    Result := False;
  end;
end;

function DetectGpu(var HasNvidia: Boolean): String;
var
  Locator, Services, Items, Item: Variant;
  I: Integer;
  NameStr, Summary: String;
begin
  Result := '';
  HasNvidia := False;
  Summary := '';
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Services := Locator.ConnectServer('.', 'root\cimv2');
    Items := Services.ExecQuery('SELECT Name FROM Win32_VideoController');
    for I := 0 to Items.Count - 1 do
    begin
      Item := Items.ItemIndex(I);
      if (not VarIsNull(Item.Name)) and (not VarIsEmpty(Item.Name)) then
      begin
        NameStr := Trim(String(Item.Name));
        if NameStr <> '' then
        begin
          if Summary <> '' then
            Summary := Summary + ', ';
          Summary := Summary + NameStr;
          if Pos('nvidia', LowerCase(NameStr)) > 0 then
            HasNvidia := True;
        end;
      end;
    end;
    Result := Summary;
  except
    Result := '';
    HasNvidia := False;
  end;
end;

function RecommendProfile(Cores: Integer; RamGB: Double): String;
begin
  if (Cores <= 4) or (RamGB < 8.0) then
    Result := 'economy'
  else if (Cores >= 10) and (RamGB >= 16.0) then
    Result := 'max'
  else
    Result := 'balanced';
end;

function GetTargetSpaceMB(var FreeMB: Cardinal): Boolean;
var
  CheckDir: String;
  TotalMB: Cardinal;
begin
  Result := False;
  FreeMB := 0;
  try
    CheckDir := WizardDirValue;
    if (CheckDir = '') or (not DirExists(CheckDir)) then
      CheckDir := ExtractFileDrive(CheckDir) + '\';
    if CheckDir = '\' then
      CheckDir := ExpandConstant('{localappdata}');
    Result := GetSpaceOnDisk(CheckDir, True, FreeMB, TotalMB);
  except
    Result := False;
  end;
end;

procedure UpdatePerfPageContent;
var
  HwText, WarnText, AvxText, GpuText: String;
  FreeMB: Cardinal;
  NextTop: Integer;
begin
  if DetectedAVX2 then
    AvxText := CustomMessage('PerfYes')
  else
    AvxText := CustomMessage('PerfNo');

  if DetectedGpuName <> '' then
    GpuText := DetectedGpuName
  else
    GpuText := CustomMessage('PerfGpuNone');

  HwText :=
    CustomMessage('PerfHardwareHeader') + #13#10 +
    CustomMessage('PerfRamLabel') + ': ' + Format('%.1f', [DetectedRamGB]) + ' GB   |   ' +
    CustomMessage('PerfCoresLabel') + ': ' + IntToStr(DetectedCores) + '   |   ' +
    'AVX2: ' + AvxText + #13#10 +
    'GPU: ' + GpuText;

  if DetectedHasNvidia then
    HwText := HwText + #13#10 + CustomMessage('PerfGpuPending');

  HardwareLabel.Caption := HwText;

  WarnText := '';
  if not IsWin64 then
    WarnText := WarnText + #13#10 + CustomMessage('PerfWarn64Bit');
  if not DetectedAVX2 then
    WarnText := WarnText + #13#10 + CustomMessage('PerfWarnAvx2');
  if DetectedRamGB < MIN_RAM_GB then
    WarnText := WarnText + #13#10 + CustomMessage('PerfWarnRam');
  if GetTargetSpaceMB(FreeMB) and (FreeMB < MIN_DISK_MB) then
    WarnText := WarnText + #13#10 + CustomMessage('PerfWarnDisk');

  if WarnText <> '' then
  begin
    WarnLabel.Caption := CustomMessage('PerfWarnHeader') + WarnText;
    WarnLabel.Top := HardwareLabel.Top + HardwareLabel.Height + ScaleY(8);
    WarnLabel.Visible := True;
    NextTop := WarnLabel.Top + WarnLabel.Height + ScaleY(12);
  end
  else
  begin
    WarnLabel.Visible := False;
    NextTop := HardwareLabel.Top + HardwareLabel.Height + ScaleY(14);
  end;

  ProfileHeaderLabel.Top := NextTop;
  RadioEconomy.Top := ProfileHeaderLabel.Top + ProfileHeaderLabel.Height + ScaleY(8);
  RadioBalanced.Top := RadioEconomy.Top + RadioEconomy.Height + ScaleY(6);
  RadioMax.Top := RadioBalanced.Top + RadioBalanced.Height + ScaleY(6);
end;

procedure InitializeWizard;
var
  Recommended: String;
  RecTag: String;
begin
  DetectedRamGB := DetectRamGB;
  DetectedCores := DetectLogicalCores;
  DetectedAVX2 := DetectAVX2;
  DetectedGpuName := DetectGpu(DetectedHasNvidia);
  Recommended := RecommendProfile(DetectedCores, DetectedRamGB);
  RecTag := ' [' + CustomMessage('PerfRecommended') + ']';

  PerfPage := CreateCustomPage(
    wpSelectTasks,
    CustomMessage('PerfPageTitle'),
    CustomMessage('PerfPageDesc')
  );

  HardwareLabel := TNewStaticText.Create(PerfPage);
  HardwareLabel.Parent := PerfPage.Surface;
  HardwareLabel.Left := 0;
  HardwareLabel.Top := 0;
  HardwareLabel.Width := PerfPage.SurfaceWidth;
  HardwareLabel.WordWrap := True;
  HardwareLabel.AutoSize := True;

  WarnLabel := TNewStaticText.Create(PerfPage);
  WarnLabel.Parent := PerfPage.Surface;
  WarnLabel.Left := 0;
  WarnLabel.Width := PerfPage.SurfaceWidth;
  WarnLabel.WordWrap := True;
  WarnLabel.AutoSize := True;
  WarnLabel.Font.Color := $001E3AC8;
  WarnLabel.Font.Style := [fsBold];
  WarnLabel.Visible := False;

  ProfileHeaderLabel := TNewStaticText.Create(PerfPage);
  ProfileHeaderLabel.Parent := PerfPage.Surface;
  ProfileHeaderLabel.Left := 0;
  ProfileHeaderLabel.Width := PerfPage.SurfaceWidth;
  ProfileHeaderLabel.WordWrap := True;
  ProfileHeaderLabel.AutoSize := True;
  ProfileHeaderLabel.Font.Style := [fsBold];
  ProfileHeaderLabel.Caption := CustomMessage('PerfProfileHeader');

  RadioEconomy := TNewRadioButton.Create(PerfPage);
  RadioEconomy.Parent := PerfPage.Surface;
  RadioEconomy.Left := ScaleX(4);
  RadioEconomy.Width := PerfPage.SurfaceWidth - ScaleX(8);
  RadioEconomy.Height := ScaleY(20);
  RadioEconomy.Caption := CustomMessage('PerfEconomy');
  if Recommended = 'economy' then
    RadioEconomy.Caption := RadioEconomy.Caption + RecTag;

  RadioBalanced := TNewRadioButton.Create(PerfPage);
  RadioBalanced.Parent := PerfPage.Surface;
  RadioBalanced.Left := ScaleX(4);
  RadioBalanced.Width := PerfPage.SurfaceWidth - ScaleX(8);
  RadioBalanced.Height := ScaleY(20);
  RadioBalanced.Caption := CustomMessage('PerfBalanced');
  if Recommended = 'balanced' then
    RadioBalanced.Caption := RadioBalanced.Caption + RecTag;

  RadioMax := TNewRadioButton.Create(PerfPage);
  RadioMax.Parent := PerfPage.Surface;
  RadioMax.Left := ScaleX(4);
  RadioMax.Width := PerfPage.SurfaceWidth - ScaleX(8);
  RadioMax.Height := ScaleY(20);
  RadioMax.Caption := CustomMessage('PerfMax');
  if Recommended = 'max' then
    RadioMax.Caption := RadioMax.Caption + RecTag;

  if Recommended = 'economy' then
    RadioEconomy.Checked := True
  else if Recommended = 'max' then
    RadioMax.Checked := True
  else
    RadioBalanced.Checked := True;

  UpdatePerfPageContent;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (PerfPage <> nil) and (CurPageID = PerfPage.ID) then
    UpdatePerfPageContent;
end;

procedure WriteInitialConfig;
var
  ConfigDir, ConfigPath, Profile, AutostartStr, JsonText: String;
  Threads, StepMs: Integer;
begin
  ConfigDir := ExpandConstant('{userappdata}\Transcrypty');
  ConfigPath := ConfigDir + '\config.json';
  if FileExists(ConfigPath) then
    Exit;

  if RadioEconomy.Checked then
  begin
    Profile := 'economy';
    Threads := 2;
    StepMs := 600;
  end
  else if RadioMax.Checked then
  begin
    Profile := 'max';
    Threads := 6;
    StepMs := 300;
  end
  else
  begin
    Profile := 'balanced';
    Threads := 4;
    StepMs := 400;
  end;

  if WizardIsTaskSelected('autostart') then
    AutostartStr := 'true'
  else
    AutostartStr := 'false';

  JsonText :=
    '{' + #13#10 +
    '  "version": 2,' + #13#10 +
    '  "profile": "' + Profile + '",' + #13#10 +
    '  "threads": ' + IntToStr(Threads) + ',' + #13#10 +
    '  "step_ms": ' + IntToStr(StepMs) + ',' + #13#10 +
    '  "autostart": ' + AutostartStr + ',' + #13#10 +
    '  "notch_pos": null,' + #13#10 +
    '  "benchmarked": false' + #13#10 +
    '}' + #13#10;

  ForceDirectories(ConfigDir);
  SaveStringToFile(ConfigPath, JsonText, False);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    WriteInitialConfig;
end;
