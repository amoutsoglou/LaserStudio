@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title LaserStudio - Upload to GitHub

set "OWNER=amoutsoglou"
set "REPO=LaserStudio"

echo ============================================
echo   LaserStudio  ^>  GitHub  (%OWNER%/%REPO%)
echo ============================================
echo.

rem ---------- git
set "GIT=git"
where git >nul 2>nul || (
  if exist "C:\Program Files\Git\cmd\git.exe" (set "GIT=C:\Program Files\Git\cmd\git.exe") else (
    echo [*] Λείπει το Git - εγκατάσταση με winget...
    winget install --id Git.Git -e --silent --accept-package-agreements --accept-source-agreements
    set "GIT=C:\Program Files\Git\cmd\git.exe"
  )
)
"%GIT%" --version >nul 2>nul || (echo [X] Το Git δεν βρέθηκε. Κλείσε και ξανάτρεξε το αρχείο. & pause & exit /b 1)

rem ---------- GitHub CLI
set "GH=gh"
where gh >nul 2>nul || (
  if exist "C:\Program Files\GitHub CLI\gh.exe" (set "GH=C:\Program Files\GitHub CLI\gh.exe") else (
    echo [*] Λείπει το GitHub CLI - εγκατάσταση με winget...
    winget install --id GitHub.cli -e --silent --accept-package-agreements --accept-source-agreements
    set "GH=C:\Program Files\GitHub CLI\gh.exe"
  )
)
"%GH%" --version >nul 2>nul || (echo [X] Το GitHub CLI δεν βρέθηκε. Κλείσε και ξανάτρεξε το αρχείο. & pause & exit /b 1)

"%GH%" auth status >nul 2>nul || (
  echo [*] Σύνδεση στο GitHub - θα ανοίξει ο browser...
  "%GH%" auth login --hostname github.com --git-protocol https --web
  "%GH%" auth status >nul 2>nul || (echo [X] Η σύνδεση στο GitHub απέτυχε. & pause & exit /b 1)
)
"%GH%" auth setup-git >nul 2>nul

rem ---------- local repo
if not exist ".git" (
  "%GIT%" init -b main >nul
  echo [OK] Νέο git repository
)
"%GIT%" config user.name >nul 2>nul || "%GIT%" config user.name "Athanasios Moutsoglou"
"%GIT%" config user.email >nul 2>nul || "%GIT%" config user.email "%OWNER%@users.noreply.github.com"

"%GIT%" add -A
"%GIT%" diff --cached --quiet && (echo [i] Καμία νέα αλλαγή για commit.) || (
  "%GIT%" commit -m "LaserStudio: new UI (dark/light theme, rulers, handles, macros, autosave)" >nul
  echo [OK] Commit
)

rem ---------- remote repo
"%GH%" repo view %OWNER%/%REPO% >nul 2>nul
if errorlevel 1 (
  echo.
  echo [*] Δημιουργία PUBLIC repo %OWNER%/%REPO%...
  set "VIS=--public"
  "%GH%" repo create %OWNER%/%REPO% !VIS! --description "Laser design and GRBL control for diode lasers (Python/tkinter)" --source . --remote origin --push
  if errorlevel 1 (echo [X] Αποτυχία δημιουργίας repo. & pause & exit /b 1)
) else (
  "%GIT%" remote get-url origin >nul 2>nul || "%GIT%" remote add origin https://github.com/%OWNER%/%REPO%.git
  "%GIT%" push -u origin main
  if errorlevel 1 (echo [X] Αποτυχία push. & pause & exit /b 1)
)
echo [OK] Ο κώδικας ανέβηκε.

rem ---------- optional: exe as Release
if exist "dist\LaserStudio.exe" (
  echo.
  choice /c YN /n /m "Να ανέβει και το dist\LaserStudio.exe ως Release (download); [Y/N]: "
  if not errorlevel 2 (
    for /f "tokens=1-3 delims=/.- " %%a in ("%date%") do set "D=%%c%%b%%a"
    set "TAG=v2-!D!-%RANDOM%"
    "%GH%" release create !TAG! "dist\LaserStudio.exe" --repo %OWNER%/%REPO% --title "LaserStudio !TAG!" --notes "Windows build (PyInstaller, one file)."
    if errorlevel 1 (echo [X] Αποτυχία Release.) else (echo [OK] Release !TAG!)
  )
)

echo.
echo   https://github.com/%OWNER%/%REPO%
start "" "https://github.com/%OWNER%/%REPO%"
pause
