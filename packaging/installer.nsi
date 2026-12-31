; 拾微（Shiwei）文献助手独立分发版安装脚本（NSIS 3.x，用户级安装，无需管理员）
; 安装 / 卸载选项：
;   - 安装（覆盖安装时）可选「使用旧配置，恢复旧目录」（默认）或「清空旧数据」；
;     静默安装默认保留旧数据，加参数 /CLEARDATA 可静默清空旧数据。
;   - 卸载默认只删除程序本体、快捷方式与注册表，保留用户数据与引导配置；
;     卸载界面可勾选「同时删除配置与用户数据」；静默卸载默认保留，加参数 /DELETEUSERDATA 可静默删除。
Unicode true
RequestExecutionLevel user
SetCompressor /SOLID lzma

!include "nsDialogs.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"

!define APPNAME "Shiwei"
!define APPZH "拾微"
!define APPVER "1.5.2"
!define APPPUBLISHER "拾微"
!ifndef PROJECT_ROOT
  !define PROJECT_ROOT ".."
!endif
!define ICON "${PROJECT_ROOT}\assets\litassistant.ico"
!define DATA_HINT "$LOCALAPPDATA\ShiweiData"

Name "${APPZH} 文献助手 ${APPVER}"
OutFile "${PROJECT_ROOT}\installer\Shiwei-Setup-${APPVER}.exe"
InstallDir "$LOCALAPPDATA\${APPNAME}"
InstallDirRegKey HKCU "Software\${APPNAME}" "InstallDir"
DirText "选择安装目录（默认安装到当前用户目录，无需管理员权限）："
ShowInstDetails show
ShowUnInstDetails show

Icon "${ICON}"
UninstallIcon "${ICON}"

Page custom DataPage DataPageLeave
Page directory
Page instfiles
UninstPage uninstConfirm
UninstPage custom un.DataPage un.DataPageLeave
UninstPage instfiles

Var DataChoice
Var OldInstallDir
Var DataRadioKeep
Var DataRadioClear
Var UnDeleteData
Var UnDataCheck

; 运行中的程序（主窗口与 --service 后台进程同名）会锁住 ${APPNAME}.exe 与 _internal 里的文件，
; 导致覆盖安装或卸载删除失败（卸载器只剩半截文件夹且 uninstall.exe 被删）；安装/卸载前先结束进程
!macro STOP_APP
  nsExec::ExecToLog '"$SYSDIR\taskkill.exe" /F /T /IM ${APPNAME}.exe'
  Pop $0
  Sleep 1000
  nsExec::ExecToLog '"$SYSDIR\taskkill.exe" /F /IM ${APPNAME}.exe'
  Pop $0
  Sleep 400
!macroend

Function .onInit
  StrCpy $DataChoice "keep"
  StrCpy $UnDeleteData "0"
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/CLEARDATA" $R1
  ${IfNot} ${Errors}
    StrCpy $DataChoice "clear"
  ${EndIf}
FunctionEnd

; 覆盖安装选项页：仅当检测到旧安装或旧数据时显示
Function DataPage
  ReadRegStr $OldInstallDir HKCU "Software\${APPNAME}" "InstallDir"
  StrCmp $OldInstallDir "" 0 DataPageDetected
  IfFileExists "$APPDATA\${APPNAME}\bootstrap.json" DataPageDetected
  IfFileExists "${DATA_HINT}\config.json" DataPageDetected
  Abort
DataPageDetected:
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${NSD_CreateLabel} 0 0 100% 12u "检测到之前安装过 ${APPZH} 或已有用户数据。请选择本次安装如何处理旧配置与旧目录："
  Pop $0
  ${NSD_CreateRadioButton} 0 18u 100% 12u "使用旧配置，恢复旧目录（推荐）"
  Pop $DataRadioKeep
  ${NSD_CreateLabel} 10u 33u 92% 26u "保留原有课题、简报、标注、AI 设置与引导配置；继续使用原安装目录（如之前记录过）和原数据目录。"
  Pop $0
  ${NSD_CreateRadioButton} 0 64u 100% 12u "清空旧数据"
  Pop $DataRadioClear
  ${NSD_CreateLabel} 10u 79u 92% 26u "删除原有课题配置、简报、标注、AI 设置与引导配置，按全新状态重新初始化（程序文件由新版本覆盖）。"
  Pop $0
  ${If} $OldInstallDir != ""
    ${NSD_CreateLabel} 0 110u 100% 10u "原安装目录：$OldInstallDir"
  ${Else}
    ${NSD_CreateLabel} 0 110u 100% 10u "未检测到旧安装目录记录，将使用默认安装目录（可在下一步修改）。"
  ${EndIf}
  Pop $0
  ${NSD_CreateLabel} 0 124u 100% 24u "默认数据目录：${DATA_HINT}（如之前自定义过数据目录，选「使用旧配置」会继续沿用原数据目录）。"
  Pop $0
  ${If} $DataChoice == "clear"
    ${NSD_Check} $DataRadioClear
  ${Else}
    ${NSD_Check} $DataRadioKeep
  ${EndIf}
  nsDialogs::Show
FunctionEnd

Function DataPageLeave
  ${NSD_GetState} $DataRadioClear $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $DataChoice "clear"
  ${Else}
    StrCpy $DataChoice "keep"
  ${EndIf}
  ReadRegStr $OldInstallDir HKCU "Software\${APPNAME}" "InstallDir"
  ${If} $DataChoice == "keep"
  ${AndIf} $OldInstallDir != ""
    StrCpy $INSTDIR $OldInstallDir
  ${EndIf}
FunctionEnd

Function un.onInit
  StrCpy $UnDeleteData "0"
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/DELETEUSERDATA" $R1
  ${IfNot} ${Errors}
    StrCpy $UnDeleteData "1"
  ${EndIf}
FunctionEnd

; 卸载选项页：默认保留用户数据，可勾选同时删除配置与用户数据
Function un.DataPage
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${NSD_CreateLabel} 0 0 100% 30u "卸载 ${APPZH} 文献助手将移除程序文件、快捷方式和开始菜单项。默认保留用户数据（课题、简报、标注、AI 设置与引导配置），下次安装后可继续使用。"
  Pop $0
  ${NSD_CreateCheckbox} 0 42u 100% 12u "同时删除配置与用户数据（课题、简报、标注、AI 设置——删除后不可恢复）"
  Pop $UnDataCheck
  ${If} $UnDeleteData == "1"
    ${NSD_Check} $UnDataCheck
  ${EndIf}
  ${NSD_CreateLabel} 0 64u 100% 28u "不勾选则只卸载程序本体。用户数据位置：${DATA_HINT}（如自定义过数据目录，以实际目录为准）；引导配置：%APPDATA%\${APPNAME}\bootstrap.json。"
  Pop $0
  nsDialogs::Show
FunctionEnd

Function un.DataPageLeave
  ${NSD_GetState} $UnDataCheck $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $UnDeleteData "1"
  ${Else}
    StrCpy $UnDeleteData "0"
  ${EndIf}
FunctionEnd

Section "主程序" SecMain
  !insertmacro STOP_APP
  SetOutPath "$INSTDIR"
  File /r "${PROJECT_ROOT}\dist\Shiwei\*.*"
  ${If} $DataChoice == "clear"
    ; 清空旧数据：只清理数据根中应用管理的条目（课题配置、文献库与标注、简报、提示词与引导配置）
    nsExec::ExecToLog '"$INSTDIR\Shiwei.exe" --reset-data'
    Pop $0
    Delete "$APPDATA\${APPNAME}\bootstrap.json"
    Delete "$APPDATA\${APPNAME}\restart.flag"
  ${EndIf}
  WriteRegStr HKCU "Software\${APPNAME}" "InstallDir" "$INSTDIR"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayName" "${APPZH} · 文献助手（文献简报与桌面阅读器）"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayIcon" '"$INSTDIR\Shiwei.exe"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "Publisher" "${APPPUBLISHER}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayVersion" "${APPVER}"
  ; 快捷方式统一带「（独立版）」后缀，避免覆盖自用版 LitAssistant 的桌面「拾微.lnk」与开始菜单「拾微 文献助手」
  CreateDirectory "$SMPROGRAMS\${APPZH}（独立版）"
  CreateShortcut "$SMPROGRAMS\${APPZH}（独立版）\${APPZH}（独立版）.lnk" "$INSTDIR\Shiwei.exe" "" "$INSTDIR\Shiwei.exe" 0
  CreateShortcut "$SMPROGRAMS\${APPZH}（独立版）\重置界面配置并启动（独立版）.lnk" "$INSTDIR\Shiwei.exe" "--reset-profile" "$INSTDIR\Shiwei.exe" 0
  CreateShortcut "$SMPROGRAMS\${APPZH}（独立版）\卸载 ${APPZH}（独立版）.lnk" "$INSTDIR\uninstall.exe" "" "$INSTDIR\uninstall.exe" 0
  CreateShortcut "$DESKTOP\${APPZH}（独立版）.lnk" "$INSTDIR\Shiwei.exe" "" "$INSTDIR\Shiwei.exe" 0
SectionEnd

Section "安装完成后启动" SecRun
  IfSilent SecRunDone
  Exec '"$INSTDIR\Shiwei.exe"'
  SecRunDone:
SectionEnd

Section "Uninstall"
  !insertmacro STOP_APP
  ${If} $UnDeleteData == "1"
    ; 同时删除配置与用户数据：先由程序按当前实际数据根清理应用管理的条目与引导配置
    StrCpy $0 "missing"
    ${If} ${FileExists} "$INSTDIR\Shiwei.exe"
      nsExec::ExecToLog '"$INSTDIR\Shiwei.exe" --reset-data'
      Pop $0
    ${EndIf}
    Delete "$APPDATA\${APPNAME}\bootstrap.json"
    Delete "$APPDATA\${APPNAME}\restart.flag"
    ${If} $0 != "0"
      ; 兜底：程序文件缺失或清理失败时，直接删除默认数据根（独立版数据根专用于本程序）
      RMDir /r "${DATA_HINT}"
    ${EndIf}
  ${EndIf}
  Delete "$DESKTOP\${APPZH}（独立版）.lnk"
  Delete "$SMPROGRAMS\${APPZH}（独立版）\${APPZH}（独立版）.lnk"
  Delete "$SMPROGRAMS\${APPZH}（独立版）\重置界面配置并启动（独立版）.lnk"
  Delete "$SMPROGRAMS\${APPZH}（独立版）\卸载 ${APPZH}（独立版）.lnk"
  RMDir "$SMPROGRAMS\${APPZH}（独立版）"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}"
  DeleteRegKey HKCU "Software\${APPNAME}"
  RMDir /r "$INSTDIR"
  IfFileExists "$INSTDIR\*.*" 0 uninst_done
    Sleep 1200
    RMDir /r "$INSTDIR"
  IfFileExists "$INSTDIR\*.*" 0 uninst_done
    Sleep 1200
    RMDir /r /REBOOTOK "$INSTDIR"
  uninst_done:
  ; 默认卸载只移除程序与快捷方式，保留用户数据根（课题 config.json、简报、标注）与引导配置，
  ; 这样安装新版本（直接覆盖安装，或先卸载再安装）都可沿用之前的课题，不需要重新新建。
  ; 如需彻底清空，可在卸载界面勾选「同时删除配置与用户数据」。
SectionEnd
