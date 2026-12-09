@echo off
rem Windows: double-click this file to open the app in your browser.
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 -m sivrtse %*
  goto :end
)
where python >nul 2>nul
if %errorlevel%==0 (
  python -m sivrtse %*
  goto :end
)
echo Python 3 ვერ ვიპოვე. ჩამოტვირთე: https://www.python.org/downloads/
echo (ინსტალაციისას მონიშნე "Add python.exe to PATH")
:end
pause
