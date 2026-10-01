!macro customInstall
  DetailPrint "Checking Microsoft SQL Server prerequisites..."
  IfFileExists "$INSTDIR\resources\runtime\prerequisites\VsbPrerequisiteHelper.exe" 0 prereq_missing
  ExecWait '"$INSTDIR\resources\runtime\prerequisites\VsbPrerequisiteHelper.exe" --vc "$INSTDIR\resources\runtime\prerequisites\vc_redist.x64.exe" --odbc "$INSTDIR\resources\runtime\prerequisites\msodbcsql18-x64.msi"' $0
  ${If} $0 != 0
  ${AndIf} $0 != 3010
    MessageBox MB_ICONSTOP "Microsoft ODBC Driver 18 prerequisites could not be installed (exit code $0). Setup cannot continue."
    Abort
  ${EndIf}
  Goto prereq_done
prereq_missing:
  MessageBox MB_ICONSTOP "The bundled SQL Server prerequisite installer is missing. Setup cannot continue."
  Abort
prereq_done:
  WriteRegStr HKLM "Software\Classes\visual-sql-builder" "" "URL:Visual SQL Builder"
  WriteRegStr HKLM "Software\Classes\visual-sql-builder" "URL Protocol" ""
  WriteRegStr HKLM "Software\Classes\visual-sql-builder\DefaultIcon" "" '"$INSTDIR\Visual SQL Builder.exe",0'
  WriteRegStr HKLM "Software\Classes\visual-sql-builder\shell\open\command" "" '"$INSTDIR\Visual SQL Builder.exe" "%1"'
!macroend

!macro customUnInstall
  DeleteRegKey HKLM "Software\Classes\visual-sql-builder"
!macroend
