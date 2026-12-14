@echo off
rem Fetch every data source, then build and check a new warehouse. Run from this
rem folder (PowerShell: .\refresh.bat). The app can stay running: it switches to
rem the new build once it passes its checks, and keeps the old one if not.
rem Each run is logged for the charts on the Data status page.
rem The window waits for a key at the end so the messages can be read, except for
rem the scheduled run (--nightly) or when WM_NO_PAUSE is set.
cd /d "%~dp0"
set "WM_REFRESH_HOLD=1"
for %%a in (%*) do if /i "%%~a"=="--nightly" set "WM_REFRESH_HOLD="
for %%a in (%*) do if /i "%%~a"=="--due" set "WM_REFRESH_HOLD="
if defined WM_NO_PAUSE set "WM_REFRESH_HOLD="
call "%~dp0scripts\find-conda.bat" || goto :nosetup
call "%CONDA_BAT%" activate worldmodel || goto :nosetup
worldmodel-data refresh %*
rem 3: built and live, but some sources could not be fetched (they kept their older data)
if errorlevel 3 if not errorlevel 4 goto :partial
if errorlevel 1 goto :failed
echo.
echo Refresh done. Reload the app to see the new data; details are on the Data status page.
call :hold
exit /b 0

:partial
echo.
echo Refresh done and built: the app shows the new data. The sources listed above could not be fetched
echo this time and kept their older data; Data status lists them. Reload the app to see the rest.
call :hold
exit /b 3

:failed
echo.
echo Refresh did not finish cleanly; see the messages above. The app keeps showing the last good build.
echo Build reports are in var\warehouse\reports (newest file first).
call :hold
exit /b 1

:nosetup
echo Run setup.bat first.
call :hold
exit /b 1

:hold
if defined WM_REFRESH_HOLD (echo. & pause)
exit /b 0
