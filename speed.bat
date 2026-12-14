@echo off
rem Time every API call that needs no inputs, one after another, and open a report of the slowest
rem (also kept on the app's Speed page, Data menu > Speed > Sweeps). Uses the running app if
rem start.bat is running, else reads the warehouse itself. Pages and map layers are timed from the
rem Speed page's "Time everything" button, which needs the web app.
rem   .\speed.bat                 every call
rem   .\speed.bat --only outlook  only calls whose address has this in it
rem   .\speed.bat --layers       time every map layer on and off (opens the Speed page)
cd /d "%~dp0"
call "%~dp0scripts\find-conda.bat" || exit /b 1
call "%CONDA_BAT%" activate worldmodel || (echo Run setup.bat first. & exit /b 1)
python -m worldmodel_api.speed %*
if errorlevel 1 (
  echo.
  echo The sweep stopped early; see above. What was timed is kept.
  pause
  exit /b 1
)
echo.
pause
exit /b 0
