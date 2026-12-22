; Tiniebla Downloader - Instalador y desinstalador (NSIS 3). No se compila a mano: lo arma `python instalador/armar.py`.
;
; Instala por usuario (sin administrador). Queda así (la app cuenta con esta disposición para actualizarse):
;   INSTDIR\app\           el código
;   INSTDIR\python\        Python embebible con las dependencias
;   INSTDIR\herramientas\  ffmpeg, ffprobe y qjs
;   INSTDIR\Desinstalar.exe
; Correr un Setup encima actualiza. Las descargas no se tocan nunca; los ajustes solo si se pide al desinstalar.
;   /S                      callado
;   /PRUEBA=C:\carpeta      todo adentro de esa carpeta (accesos directos incluidos), sin tocar registro ni escritorio
Unicode true
ManifestDPIAware true
!include MUI2.nsh
!include LogicLib.nsh
!include FileFunc.nsh
!include WinVer.nsh
!include x64.nsh
!include nsDialogs.nsh

; Los colores de ui/tema.py
!define FONDO 14161A
!define TEXTO EEEEEE
!define APAGADO 8892A0
!define NOMBRE "Tiniebla Downloader"
; Sin espacio: el actualizador de la app busca esta clave para anotar la versión nueva
!define DESINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\TinieblaDownloader"

Name "${NOMBRE}"
OutFile "${SALIDA}"
InstallDir "$LOCALAPPDATA\Programs\${NOMBRE}"
InstallDirRegKey HKCU "${DESINST}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64
SetFont "Segoe UI" 9
BrandingText "Tiniebla Studio · San Martín de los Andes, Argentina"
ShowInstDetails nevershow
ShowUninstDetails nevershow
VIProductVersion "${VERSION}.0"
VIFileVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${NOMBRE}"
VIAddVersionKey "CompanyName" "Tiniebla Studio"
VIAddVersionKey "LegalCopyright" "Tiniebla Studio"
VIAddVersionKey "FileDescription" "Instalador de ${NOMBRE}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"

Var Prueba        ; carpeta de /PRUEBA, o vacío
Var Datos         ; carpeta de ajustes y lista de descargas
Var Escala        ; 100, 125, 150 o 200
Var CasillaDatos
Var BorrarDatos
Var Motivo

; -- aspecto --
!define MUI_ICON "${ICONO}"
!define MUI_UNICON "${ICONO}"
!define MUI_BGCOLOR "${FONDO}"
!define MUI_TEXTCOLOR "${TEXTO}"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${DIBUJOS}\panel-100.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "${DIBUJOS}\panel-100.bmp"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_RIGHT
!define MUI_HEADERIMAGE_BITMAP "${DIBUJOS}\cabeza-100.bmp"
!define MUI_HEADERIMAGE_UNBITMAP "${DIBUJOS}\cabeza-100.bmp"
!define MUI_CUSTOMFUNCTION_GUIINIT Vestir
!define MUI_CUSTOMFUNCTION_UNGUIINIT un.Vestir
!define MUI_ABORTWARNING
!define MUI_ABORTWARNING_TEXT "¿Salir sin terminar de instalar?"

!define MUI_WELCOMEPAGE_TITLE "Instalar ${NOMBRE} ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "El gestor de descargas de Tiniebla Studio: archivos, videos y torrents en una sola lista.$\r$\n$\r$\nTrae todo lo que necesita. Ocupa ${MEGA} MB y no hace falta ser administrador.$\r$\n$\r$\nSi ya lo tenés, se actualiza. Tus descargas y ajustes no se tocan."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW VestirBienvenida
!insertmacro MUI_PAGE_WELCOME
!define MUI_PAGE_HEADER_TEXT "Instalando ${NOMBRE}"
!define MUI_PAGE_HEADER_SUBTEXT "Puede tardar un par de minutos."
!define MUI_INSTFILESPAGE_FINISHHEADER_TEXT "Listo"
!define MUI_INSTFILESPAGE_FINISHHEADER_SUBTEXT " "
!define MUI_INSTFILESPAGE_ABORTHEADER_TEXT "No se instaló"
!define MUI_INSTFILESPAGE_ABORTHEADER_SUBTEXT "No se cambió nada."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW VestirAvance
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "${NOMBRE} está instalado"
!define MUI_FINISHPAGE_TEXT "Te quedó el ícono en el escritorio y en el menú Inicio.$\r$\n$\r$\nAl cerrar la ventana sigue bajando desde la bandeja, al lado del reloj. Para salir del todo: clic derecho en su ícono y Salir."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Abrir ${NOMBRE}"
!define MUI_FINISHPAGE_RUN_FUNCTION Abrir
!define MUI_FINISHPAGE_NOREBOOTSUPPORT
!define MUI_PAGE_CUSTOMFUNCTION_SHOW VestirFinal
!insertmacro MUI_PAGE_FINISH

!define MUI_WELCOMEPAGE_TITLE "¿Desinstalar ${NOMBRE}?"
!define MUI_WELCOMEPAGE_TEXT "Se sacan el programa y sus accesos directos.$\r$\n$\r$\nLo que bajaste no se toca."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW un.VestirBienvenida
!insertmacro MUI_UNPAGE_WELCOME
UninstPage custom un.PaginaDatos un.LeerDatos
!define MUI_PAGE_HEADER_TEXT "Desinstalando ${NOMBRE}"
!define MUI_PAGE_HEADER_SUBTEXT "Ya termina."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW un.VestirAvance
!insertmacro MUI_UNPAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "${NOMBRE} se desinstaló"
!define MUI_FINISHPAGE_TEXT "Lo que bajaste sigue donde estaba."
!define MUI_FINISHPAGE_NOREBOOTSUPPORT
!define MUI_PAGE_CUSTOMFUNCTION_SHOW un.VestirFinal
!insertmacro MUI_UNPAGE_FINISH

!insertmacro MUI_LANGUAGE "SpanishInternational"

; ── Comunes a instalar y desinstalar ───────────────────────────────────────────
; Un programa abierto no se deja escribir: así se sabe sin cerrarle nada a nadie.
!macro Libre archivo
  ${If} ${FileExists} "$INSTDIR\${archivo}"
    ClearErrors
    FileOpen $0 "$INSTDIR\${archivo}" a
    ${If} ${Errors}
      StrCpy $1 "1"
    ${Else}
      FileClose $0
    ${EndIf}
  ${EndIf}
!macroend

!macro Comunes un
; Las imágenes salen en cuatro tamaños: se usa el de la escala de Windows, sin estirar
Function ${un}Vestir
  InitPluginsDir
  System::Call 'user32::GetDpiForSystem() i .r0'
  ${If} $0 >= 180
    StrCpy $Escala 200
  ${ElseIf} $0 >= 132
    StrCpy $Escala 150
  ${ElseIf} $0 >= 108
    StrCpy $Escala 125
  ${Else}
    StrCpy $Escala 100
  ${EndIf}
  SetOutPath "$PLUGINSDIR"
  File "${DIBUJOS}\panel-*.bmp"
  File "${DIBUJOS}\cabeza-*.bmp"
  SetOutPath "$TEMP"
  ${NSD_SetImage} $mui.Header.Image "$PLUGINSDIR\cabeza-$Escala.bmp" $0
  SetCtlColors $HWNDPARENT "${TEXTO}" "${FONDO}"
  GetDlgItem $0 $HWNDPARENT 1028
  SetCtlColors $0 "${APAGADO}" "${FONDO}"
  EnableWindow $0 1 ; apagado, Windows lo dibuja en relieve
  GetDlgItem $0 $HWNDPARENT 1256
  SetCtlColors $0 "${APAGADO}" "${FONDO}"
  System::Call 'dwmapi::DwmSetWindowAttribute(p $HWNDPARENT, i 20, *i 1, i 4)' ; barra de título oscura
FunctionEnd

Function ${un}VestirBienvenida
  ${NSD_SetImage} $mui.WelcomePage.Image "$PLUGINSDIR\panel-$Escala.bmp" $0
  GetDlgItem $0 $HWNDPARENT 1045
  ShowWindow $0 0 ; las rayas grabadas de Windows se ven blancas sobre el fondo oscuro
FunctionEnd

Function ${un}VestirAvance
  FindWindow $0 "#32770" "" $HWNDPARENT
  SetCtlColors $0 "${TEXTO}" "${FONDO}"
  GetDlgItem $1 $HWNDPARENT 1035
  ShowWindow $1 0
  GetDlgItem $1 $HWNDPARENT 1036
  ShowWindow $1 0
  GetDlgItem $1 $0 1016
  ShowWindow $1 0
  GetDlgItem $1 $0 1027
  ShowWindow $1 0
  GetDlgItem $1 $0 1006
  SetCtlColors $1 "${TEXTO}" "${FONDO}"
  GetDlgItem $1 $0 1004
  System::Call 'uxtheme::SetWindowTheme(p $1, w " ", w " ")'
  SendMessage $1 0x409 0 0x00FFD200  ; barra cian (BGR)
  SendMessage $1 0x2001 0 0x002B221E
FunctionEnd


Function ${un}EsperarCierre
  otra:
  StrCpy $1 ""
  !insertmacro Libre "python\pythonw.exe"
  !insertmacro Libre "python\python.exe"
  !insertmacro Libre "herramientas\ffmpeg.exe"
  !insertmacro Libre "herramientas\ffprobe.exe"
  !insertmacro Libre "herramientas\qjs.exe"
  ${If} $1 != ""
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${NOMBRE} está abierto.$\r$\n$\r$\nCerrar la ventana no alcanza: sigue en la bandeja, al lado del reloj. Hacé clic derecho en su ícono, elegí Salir y tocá Reintentar." /SD IDCANCEL IDRETRY otra
    SetErrorLevel 2
    Abort "${NOMBRE} está abierto. No se cambió nada."
  ${EndIf}
FunctionEnd

; Con /PRUEBA los accesos directos y los datos van adentro de esa carpeta.
Function ${un}Lugar
  StrCpy $Prueba ""
  StrCpy $Datos "$APPDATA\${NOMBRE}"
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/PRUEBA=" $1
  ${IfNot} ${Errors}
  ${AndIf} $1 != ""
    StrCpy $Prueba "$1"
    StrCpy $Datos "$1\datos"
  ${EndIf}
FunctionEnd
!macroend
!insertmacro Comunes ""
!insertmacro Comunes "un."

; ── Instalar ───────────────────────────────────────────────────────────────────
Function VestirFinal
  GetDlgItem $0 $HWNDPARENT 1045
  ShowWindow $0 0
  ${NSD_SetImage} $mui.FinishPage.Image "$PLUGINSDIR\panel-$Escala.bmp" $0
  ; con el tema de Windows la casilla ignora el color del texto
  System::Call 'uxtheme::SetWindowTheme(p $mui.FinishPage.Run, w " ", w " ")'
  SetCtlColors $mui.FinishPage.Run "${TEXTO}" "${FONDO}"
FunctionEnd

Function Abrir
  ${If} $Prueba != ""
    System::Call 'kernel32::SetEnvironmentVariable(t "TDL_DATA_DIR", t "$Datos")'
  ${EndIf}
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\python\pythonw.exe" "$INSTDIR\app\main.py"'
FunctionEnd

Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "${NOMBRE} necesita Windows 10 u 11 de 64 bits." /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  Call Lugar
  ${If} $Prueba != ""
    CreateDirectory "$Prueba"
    StrCpy $INSTDIR "$Prueba\${NOMBRE}"
  ${EndIf}
FunctionEnd

!macro Poner carpeta
  ${If} ${FileExists} "$INSTDIR\${carpeta}\*.*"
    ClearErrors
    Rename "$INSTDIR\${carpeta}" "$INSTDIR\${carpeta}.anterior"
    ${If} ${Errors}
      StrCpy $Motivo "Windows tiene ocupada la carpeta «${carpeta}». Cerrá ${NOMBRE} y probá de nuevo."
      Goto deshacer
    ${EndIf}
  ${EndIf}
  ClearErrors
  Rename "$INSTDIR\${carpeta}.nueva" "$INSTDIR\${carpeta}"
  ${If} ${Errors}
    StrCpy $Motivo "No se pudo poner la carpeta «${carpeta}» nueva en su lugar."
    Goto deshacer
  ${EndIf}
!macroend

; Vuelve a la anterior solo si de esa carpeta llegó a haber una
!macro Volver carpeta
  ${If} ${FileExists} "$INSTDIR\${carpeta}.anterior\*.*"
    RMDir /r "$INSTDIR\${carpeta}"
    Rename "$INSTDIR\${carpeta}.anterior" "$INSTDIR\${carpeta}"
  ${EndIf}
!macroend

!macro Limpiar sufijo
  RMDir /r "$INSTDIR\app.${sufijo}"
  RMDir /r "$INSTDIR\python.${sufijo}"
  RMDir /r "$INSTDIR\herramientas.${sufijo}"
!macroend

; Lo que puede dejar una actualización cortada (la foto de la anterior). No debe sobrevivir a una instalación nueva.
!macro LimpiarActualizacion
  RMDir /r "$INSTDIR\.actualizacion_app"
  Delete "$INSTDIR\.actualizacion_app.candado"
!macroend

; En «Aplicaciones instaladas»; con /PRUEBA, a un .ini para no tocar el registro
!macro Ficha tipo nombre valor
  ${If} $Prueba == ""
    Write${tipo} HKCU "${DESINST}" "${nombre}" `${valor}`
  ${Else}
    WriteINIStr "$Prueba\registro.ini" "ficha" "${nombre}" `${valor}`
  ${EndIf}
!macroend

Section "${NOMBRE}"
  ; Si hay carpetas con esos nombres y no son nuestras, no se toca nada
  StrCpy $0 ""
  ${If} ${FileExists} "$INSTDIR\app\tdl\config.py"
    StrCpy $0 "nuestra"
  ${EndIf}
  ${If} ${FileExists} "$INSTDIR\Desinstalar.exe"
  ${AndIf} ${FileExists} "$INSTDIR\python\pythonw.exe"
    StrCpy $0 "nuestra" ; aunque una actualización cortada haya dejado app\ a medias
  ${EndIf}
  ${If} $0 == ""
    ${If} ${FileExists} "$INSTDIR\app\*.*"
    ${OrIf} ${FileExists} "$INSTDIR\python\*.*"
    ${OrIf} ${FileExists} "$INSTDIR\herramientas\*.*"
      MessageBox MB_OK|MB_ICONSTOP "La carpeta $INSTDIR ya tiene otras cosas. Movelas o elegí otra." /SD IDOK
      SetErrorLevel 2
      Abort "No se instaló."
    ${EndIf}
  ${EndIf}
  Call EsperarCierre

  ; 1) Se copia al lado y se prueba; lo que ya estaba sigue intacto.
  SetOutPath "$TEMP"
  !insertmacro Limpiar "nueva"
  !insertmacro Limpiar "anterior"
  DetailPrint "Copiando ${NOMBRE}…"
  ClearErrors
  SetDetailsPrint none
  SetOutPath "$INSTDIR\app.nueva"
  File /r "${ARBOL}\app\*.*"
  SetOutPath "$INSTDIR\python.nueva"
  File /r "${ARBOL}\python\*.*"
  SetOutPath "$INSTDIR\herramientas.nueva"
  File /r "${ARBOL}\herramientas\*.*"
  SetOutPath "$TEMP"
  SetDetailsPrint both
  ${If} ${Errors}
    StrCpy $Motivo "No se pudieron copiar los archivos. Fijate si hay lugar en el disco."
    Goto mal
  ${EndIf}
  DetailPrint "Probando que arranque…"
  nsExec::Exec /TIMEOUT=300000 '"$INSTDIR\python.nueva\python.exe" -B -c "import PySide6.QtWidgets, PySide6.QtSvg, PySide6.QtMultimediaWidgets, libtorrent, curl_cffi, py7zr, yt_dlp, Cryptodome.Cipher.AES"'
  Pop $0
  ${If} $0 != 0
    StrCpy $Motivo "${NOMBRE} no arranca en esta PC (código $0)."
    Goto mal
  ${EndIf}

  ; 2) Recién ahora se cambia una por otra.
  Call EsperarCierre
  !insertmacro Poner "app"
  !insertmacro Poner "python"
  !insertmacro Poner "herramientas"
  SetDetailsPrint none
  !insertmacro Limpiar "anterior"
  !insertmacro LimpiarActualizacion

  ; 3) Desinstalador, accesos directos y ficha en «Aplicaciones instaladas».
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  ${If} $Prueba == ""
    StrCpy $2 "$DESKTOP"
    StrCpy $3 "$SMPROGRAMS"
    StrCpy $4 ""
  ${Else}
    StrCpy $2 "$Prueba\Escritorio"
    StrCpy $3 "$Prueba\Menu Inicio"
    StrCpy $4 ' /PRUEBA="$Prueba"'
    CreateDirectory "$2"
    CreateDirectory "$3"
  ${EndIf}
  CreateShortCut "$2\${NOMBRE}.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\app\main.py"' "$INSTDIR\app\assets\icono.ico" 0 SW_SHOWNORMAL "" "Gestor de descargas de Tiniebla Studio"
  CreateShortCut "$3\${NOMBRE}.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\app\main.py"' "$INSTDIR\app\assets\icono.ico" 0 SW_SHOWNORMAL "" "Gestor de descargas de Tiniebla Studio"
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $5

  !insertmacro Ficha RegStr "DisplayName" "${NOMBRE}"
  !insertmacro Ficha RegStr "DisplayVersion" "${VERSION}"
  !insertmacro Ficha RegStr "Publisher" "Tiniebla Studio"
  !insertmacro Ficha RegStr "DisplayIcon" "$INSTDIR\app\assets\icono.ico"
  !insertmacro Ficha RegStr "InstallLocation" "$INSTDIR"
  !insertmacro Ficha RegStr "URLInfoAbout" "https://github.com/elulikk/tiniebla-downloader"
  !insertmacro Ficha RegStr "UninstallString" '"$INSTDIR\Desinstalar.exe"$4'
  !insertmacro Ficha RegStr "QuietUninstallString" '"$INSTDIR\Desinstalar.exe" /S$4'
  !insertmacro Ficha RegDWORD "EstimatedSize" $0
  !insertmacro Ficha RegDWORD "NoModify" 1
  !insertmacro Ficha RegDWORD "NoRepair" 1
  SetDetailsPrint both
  Goto fin

  deshacer:
  !insertmacro Volver "app"
  !insertmacro Volver "python"
  !insertmacro Volver "herramientas"
  mal:
  SetOutPath "$TEMP"
  !insertmacro Limpiar "nueva"
  RMDir "$INSTDIR"
  MessageBox MB_OK|MB_ICONSTOP "$Motivo$\r$\n$\r$\nSi ya lo tenías, quedó como estaba." /SD IDOK
  SetErrorLevel 2
  Abort "No se instaló."
  fin:
SectionEnd

; ── Desinstalar ────────────────────────────────────────────────────────────────
Function un.onInit
  Call un.Lugar
  StrCpy $BorrarDatos ${BST_UNCHECKED}
FunctionEnd

Function un.PaginaDatos
  !insertmacro MUI_HEADER_TEXT "Tus ajustes" "Se guardan, salvo que pidas lo contrario."
  nsDialogs::Create 1018
  Pop $0
  SetCtlColors $0 "${TEXTO}" "${FONDO}"
  GetDlgItem $1 $HWNDPARENT 1035
  ShowWindow $1 0
  GetDlgItem $1 $HWNDPARENT 1036
  ShowWindow $1 0
  ${NSD_CreateLabel} 0 0 100% 48u "Los ajustes y la lista de descargas están en:$\r$\n$Datos$\r$\n$\r$\nSi volvés a instalar, ${NOMBRE} los encuentra ahí."
  Pop $0
  SetCtlColors $0 "${TEXTO}" "${FONDO}"
  ${NSD_CreateCheckbox} 0 62u 100% 12u "Borrar también mis ajustes y la lista de descargas"
  Pop $CasillaDatos
  System::Call 'uxtheme::SetWindowTheme(p $CasillaDatos, w " ", w " ")'
  SetCtlColors $CasillaDatos "${TEXTO}" "${FONDO}"
  ${NSD_SetState} $CasillaDatos $BorrarDatos
  ${NSD_CreateLabel} 0 80u 100% 24u "Los archivos que bajaste no se borran en ningún caso."
  Pop $0
  SetCtlColors $0 "${APAGADO}" "${FONDO}"
  GetDlgItem $0 $HWNDPARENT 1
  SendMessage $0 ${WM_SETTEXT} 0 "STR:Desinstalar"
  nsDialogs::Show
FunctionEnd

Function un.LeerDatos
  ${NSD_GetState} $CasillaDatos $BorrarDatos
FunctionEnd

Function un.VestirFinal
  GetDlgItem $0 $HWNDPARENT 1045
  ShowWindow $0 0
  ${NSD_SetImage} $mui.FinishPage.Image "$PLUGINSDIR\panel-$Escala.bmp" $0
FunctionEnd

Section "Uninstall"
  Call un.EsperarCierre
  SetOutPath "$TEMP"
  SetDetailsPrint none
  ; Solo lo que puso el instalador (y lo que la app agrega adentro al actualizarse)
  !insertmacro Limpiar "nueva"
  !insertmacro Limpiar "anterior"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\herramientas"
  !insertmacro LimpiarActualizacion
  Delete "$INSTDIR\Desinstalar.exe"
  RMDir "$INSTDIR" ; si hay otras cosas, la carpeta queda

  ${If} $Prueba == ""
    ; Los accesos y la ficha son de la instalación anotada: si esta es otra copia, no se tocan
    ReadRegStr $0 HKCU "${DESINST}" "InstallLocation"
    ${If} $0 == $INSTDIR
      Delete "$DESKTOP\${NOMBRE}.lnk"
      Delete "$SMPROGRAMS\${NOMBRE}.lnk"
      DeleteRegKey HKCU "${DESINST}"
    ${EndIf}
  ${Else}
    Delete "$Prueba\Escritorio\${NOMBRE}.lnk"
    Delete "$Prueba\Menu Inicio\${NOMBRE}.lnk"
    RMDir "$Prueba\Escritorio"
    RMDir "$Prueba\Menu Inicio"
    Delete "$Prueba\registro.ini"
  ${EndIf}
  ; En modo callado la casilla no existe y queda sin marcar
  ${If} $BorrarDatos == ${BST_CHECKED}
    RMDir /r "$Datos"
  ${EndIf}
  SetDetailsPrint both
SectionEnd
