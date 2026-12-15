@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

echo ============================================
echo   Deep Cuts - Create GitHub Repo ^& Push
echo ============================================
echo.

where git >nul 2>nul
if errorlevel 1 (
    echo [ERROR] git was not found on PATH. Install Git for Windows first.
    pause
    exit /b 1
)

where gh >nul 2>nul
if errorlevel 1 (
    echo [ERROR] GitHub CLI ^(gh^) was not found on PATH. Install gh first.
    pause
    exit /b 1
)

gh auth status >nul 2>nul
if errorlevel 1 (
    echo You are not signed into GitHub CLI yet. Starting login...
    gh auth login
    if errorlevel 1 (
        echo [ERROR] GitHub login failed or was cancelled.
        pause
        exit /b 1
    )
)

set "REPO_NAME=DeepCuts"
set /p "INPUT_NAME=Repository name [%REPO_NAME%]: "
if not "%INPUT_NAME%"=="" set "REPO_NAME=%INPUT_NAME%"

set "VISIBILITY=--private"
set /p "VIS_CHOICE=Visibility: [1] Private (default)  [2] Public: "
if "%VIS_CHOICE%"=="2" set "VISIBILITY=--public"

set "REPO_DESC=Deep Cuts: Godot 4 portrait Android rhythm game prototype + standalone Python beat map generator for underground rap and pluggnb."

if not exist ".git" (
    echo.
    echo Initializing local git repository on branch 'main'...
    git init -b main
    if errorlevel 1 (
        pause
        exit /b 1
    )
)

for /f "delims=" %%A in ('git config user.name 2^>nul') do set "GIT_NAME=%%A"
if "%GIT_NAME%"=="" (
    set /p "GIT_NAME=Enter git user.name for commits: "
    git config user.name "!GIT_NAME!"
)

for /f "delims=" %%A in ('git config user.email 2^>nul') do set "GIT_EMAIL=%%A"
if "%GIT_EMAIL%"=="" (
    set /p "GIT_EMAIL=Enter git user.email for commits: "
    git config user.email "!GIT_EMAIL!"
)

echo.
echo Staging project files ^(respecting .gitignore^)...
git add .
git status --short

git diff --cached --quiet
if errorlevel 1 (
    git commit -m "Initial commit: Deep Cuts Godot 4 rhythm prototype and beat map generator"
    if errorlevel 1 (
        echo [ERROR] git commit failed.
        pause
        exit /b 1
    )
) else (
    echo Nothing new to commit; working tree already committed.
)

git remote get-url origin >nul 2>nul
if errorlevel 1 (
    echo.
    echo Creating GitHub repository "%REPO_NAME%" ^(%VISIBILITY%^) and pushing...
    gh repo create "%REPO_NAME%" %VISIBILITY% --description "%REPO_DESC%" --source=. --remote=origin --push
    if errorlevel 1 (
        echo [ERROR] Failed to create or push GitHub repository.
        pause
        exit /b 1
    )
) else (
    echo.
    echo Remote 'origin' already exists. Pushing 'main'...
    git push -u origin main
    if errorlevel 1 (
        echo [ERROR] git push failed.
        pause
        exit /b 1
    )
)

set "APK_PATH=godot_game\build\DeepCuts_Prototype_debug.apk"
set "RELEASE_TAG=v0.1.0-prototype"
if exist "%APK_PATH%" (
    echo.
    echo Uploading APK to GitHub Release "%RELEASE_TAG%"...
    gh release view "%RELEASE_TAG%" >nul 2>nul
    if errorlevel 1 (
        gh release create "%RELEASE_TAG%" "%APK_PATH%" --title "Deep Cuts Prototype (%RELEASE_TAG%)" --notes "Debug Android APK with bundled sample_track."
    ) else (
        gh release upload "%RELEASE_TAG%" "%APK_PATH%" --clobber
    )
    if errorlevel 1 (
        echo [WARNING] APK release upload failed, though the code repo was pushed.
    )
) else (
    echo [WARNING] APK not found at %APK_PATH%; skipping release upload.
)

echo.
echo Done! Opening repository info:
gh repo view --web 2>nul
if errorlevel 1 gh repo view
echo.
pause
